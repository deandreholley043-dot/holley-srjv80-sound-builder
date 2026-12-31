"""Project instruments -> verified SR-JV80 image and report."""
from __future__ import annotations
from dataclasses import dataclass, asdict, field, replace
from datetime import date
import hashlib, json, math, os
from pathlib import Path
import numpy as np
from scipy import signal
from .. import __version__, smartloop
from .. import fx as rack
from ..analysis import note_name, pitch as find_pitch, db
from ..recipe import Recipe, carry_loop, publish_audio, render
from ..loopstyles import ONESHOT, STYLES
from ..stereo import RIGHT, SIDES, WIDE, match
from . import half, image, reader
from ..patch.model import BUILT_IN, OFFICIAL, resolve
from ..patch.params import problems
from .encode import encode, FULL

RATE = 32000
CEILING = 55000                    # factory cards peak near this after the synth's own playback filter
WAV_ONLY = ("chorus", "reverb", "delay")     # recipe fields that must never reach a card


class CardError(ValueError):
    def __init__(self, issues): self.issues = issues; super().__init__("\n".join(i.text for i in issues if i.level == "error"))


@dataclass
class Issue:
    level: str                     # error | warning | note
    where: str
    text: str


@dataclass
class Options:
    brighten: bool = False         # pre-compensate for the synth's softer highs
    date: str = ""
    number: int = 100              # board number that patches use to find this card
    patches: bool = False          # experimental: also store patches on the card


def options(p, date=""): s = p.settings; return Options(bool(s.get("card_brighten")), date, int(s["card_number"]), bool(s.get("card_patches")))


@dataclass
class _Prep:                       # one card sample before placement
    name: str; asset: str; x: np.ndarray; loop: tuple | None; root: int; fine: int; expected: float | None; gain_db: float = 0.0; side: str = ""; half: bool = False


def short_name(s): return s.encode("ascii", "replace").decode().replace("?", "_")[:image.NAME].rstrip()
def card_name(ins, suffix=""):
    s = (ins.card_name or ins.name).encode("ascii", "replace").decode().replace("?", "_"); return (s[:image.NAME - len(suffix)].rstrip() + suffix)


def velocity_layers(zones):
    """Split at every velocity boundary, then merge neighbours that sound the same."""
    cuts = sorted({z.lovel for z in zones} | {z.hivel + 1 for z in zones} | {1}); cuts = [c for c in cuts if c <= 127] + [128]; out = []
    for a, b in zip(cuts, cuts[1:]):
        k = [z for z in zones if z.lovel <= a and z.hivel >= b - 1]
        if out and [id(z) for z in out[-1][2]] == [id(z) for z in k]: out[-1] = (out[-1][0], b - 1, k)
        else: out.append((a, b - 1, k))
    return [o for o in out if o[2]]


def card_layers(ins):
    """What becomes one card wave each: (low velocity, high velocity, zones)."""
    if not ins.rhythm: return velocity_layers(ins.zones)
    from ..drums import top_layers
    return [(1, 127, [z]) for z in top_layers(ins)]


def card_waves(ins):
    """Every wave the instrument needs: (key used by patches, low velocity, high velocity, zones, side, layer number)."""
    L = card_layers(ins)
    if not ins.stereo or ins.rhythm: return [(n, a, b, z, "", n) for n, (a, b, z) in enumerate(L)]
    if len(L) > 2: c = (L[0][1] + 1 + L[-1][0]) // 2; L = [(L[0][0], c - 1, L[0][2]), (c, L[-1][1], L[-1][2])]      # four tones hold two stereo strengths
    return [(n + RIGHT * (s == "right"), a, b, z, s, n) for n, (a, b, z) in enumerate(L) for s in SIDES]


def wave_name(p, ins, w, total):
    """total: how many waves the instrument has."""
    _, _, _, zs, side, n = w
    if ins.rhythm: return short_name(p.assets[min(zs, key=lambda z: z.lo).asset].name)
    return card_name(ins, (f" v{n + 1}" if total > (2 if side else 1) else " " if side else "") + side[:1].upper())


def card_recipe(a) -> Recipe:
    """The sound's own dry edits at 32 kHz. WAV-only effects are left behind here."""
    r = replace(a.recipe)
    for k in WAV_ONLY:
        if hasattr(r, k): setattr(r, k, getattr(type(r)(), k))
    new = replace(r, rate=RATE, channels="average" if r.channels == "keep" else r.channels); return carry_loop(r, new, a.frames, a.rate)


def _playback_peak(x, loop):
    e = np.concatenate([[0.0], x, [x[loop[0]] if loop else 0.0]]); return float(np.abs((3 * e[:-2] + 10 * e[1:-1] + 3 * e[2:]) / 9).max()) * FULL


def _brighten(x, loop):
    """Undo the playback filter: one pole forward, one pole backward, with the loop wrapped round."""
    y = x if not loop else np.concatenate([x, np.resize(x[loop[0]:], 256)])
    y = signal.lfilter([1], [1, 1 / 3], y); y = signal.lfilter([1], [1, 1 / 3], y[::-1])[::-1]; return y[:len(x)] * 16 / 9


def _prepare(p, a, opt, issues, stereo=False):
    """-> {side: _Prep}. Both sides come from one render, so length, loop, root and level always agree."""
    w = rendered(p, a, issues, stereo)
    if not w: return None
    if a.half_rate:
        ok, why = half.verdict(half.treble(w[1]), w[0].root if w[0].pitched else 60)
        if not ok: issues.append(Issue("warning", a.name, f"Stored at half rate, but it no longer suits that. {why}. Open Save space on this page to change it."))
    return finish(a, opt, w, a.half_rate, issues)


def finish(a, opt, w, small, issues):
    r, full, loop, wide = w; return {s: _finish(a, r, opt, full[:loop[1], c].copy() if loop else full[:, c].copy(), loop, s, issues, small) for s, c in (SIDES if wide else {"": 0}).items()}


def rendered(p, a, issues, stereo):
    """The sound at 32 kHz as the card needs it -> (recipe, audio, loop, two sides?)"""
    r = card_recipe(a); src = a.recipe; L = a.analysis["levels"]; wide = stereo and a.channels > 1 and src.channels == "keep"
    if wide: r.channels = "keep"
    elif a.channels > 1 and src.channels == "keep":
        if L.get("stereo_correlation", 1) < 0: issues.append(Issue("error", a.name, "Left and right cancel in mono. Tick Stereo on the mapping page, or choose left or right under Edits in the analyzer.")); return None
        issues.append(Issue("note", a.name, "Stereo was averaged to mono."))
    if src.looped and not r.looped: issues.append(Issue("error", a.name, "The loop is too short at 32 kHz. Find a longer loop.")); return None
    even = a.half_rate and r.looped and (r.loop_style in ("piano", "pad") or r.crossfade_ms > 0)      # half rate needs an even loop length
    if even and (r.loop_end - r.loop_start) % 2 and r.loop_style in ("piano", "pad") or even and (r.loop_end - r.loop_start) % 2 and (src.rate or a.rate) == RATE: r.loop_end -= 1
    y = render(p.original(a), a.rate, r, crossfade=not (r.looped and (src.rate or a.rate) != RATE))
    if r.looped and (src.rate or a.rate) != RATE and r.loop_style not in ("piano", "pad"):        # piano and pad loops are built to fit; frame positions were rounded: nudge the end to the best join
        best = max((smartloop.measure(y, RATE, r.loop_start, e, None, False) for e in range(max(r.loop_start + 4, r.loop_end - 4), min(len(y), r.loop_end + 4) + 1) if not even or (e - r.loop_start) % 2 == 0),
                   key=lambda l: (-l.metrics["jump"] - (1 - (l.metrics["corr"] or 0))))
        r.loop_end = best.end
        if r.crossfade_ms:
            from ..loopstyles import crossfade_loop
            y = crossfade_loop(y, r.loop_start, r.loop_end, int(r.crossfade_ms / 1000 * RATE), r.crossfade_curve)
    if r.loop_style == "sustain_release": issues.append(Issue("warning", a.name, "The part after the loop is left off: the synth keeps looping and fades with its own envelope."))
    elif r.loop_style in ("pingpong", "reverse", "reverse_pingpong", "reverse_oneshot"): issues.append(Issue("note", a.name, f"{STYLES[r.loop_style][0]} was written out as normal forward audio."))
    full, loop = publish_audio(y, r, cut_after_loop=True); return r, full, loop, wide


def _finish(a, r, opt, x, loop, side, issues, small=False):
    if small: x, loop = half.halve(x, loop, opt.brighten)
    if not loop:
        n = min(64, len(x)); x[-n:] *= np.linspace(1, 0, n); x = np.concatenate([x, np.zeros(16)])     # settle at zero
        inc = None
    else:
        s, e = loop
        while s < 1 or e - s < 64: x = np.concatenate([x, x[s:e]]); s, e = ((s + (e - s), e + (e - s)) if s < 1 else (s, e + (e - s)))
        inc = (s, e - 1)
    if a.loop_state in ("review",) and loop and side != "right": issues.append(Issue("warning", a.name, "This loop did not pass every check. Listen to it before using the card."))
    if opt.brighten and not small: x = _brighten(x, inc)
    if r.pitched: root, fine = r.root, 1024 - round(r.cents / 100 * 1024)
    else: root, fine = 60, 1024
    root += 12 * small                 # played an octave down from its new root, so the pitch is unchanged
    while fine < 0: root += 1; fine += 1024
    while fine > 2047 and root: root -= 1; fine -= 1024
    root, fine = min(root, 127), min(fine, 2047)
    f = a.analysis["pitch"]; return _Prep(a.name + (f" {side[0].upper()}" if side else ""), a.id, x, inc, root, fine, (r.root + r.cents / 100 + 12 * small) if r.pitched and f["pitched"] else None, side=side, half=small)


def _signature(q): return hashlib.sha256(q.x.tobytes() + repr((q.loop, q.root, q.fine)).encode()).hexdigest()


def plan(p, opt=None, progress=lambda i, n: True, instruments=None):
    """Prepare and place everything. -> dict used by the page and by build(). Never raises for user problems."""
    opt = opt or Options(); issues: list[Issue] = []; ins = [i for i in (instruments or p.instruments.values()) if i.on_card]
    if not ins: issues.append(Issue("error", "Card", "No instrument is ticked for the card. Create one on the Multisample mapping page.")); return dict(issues=issues, preps=[], waves=[], samples=[], use=[], free=[image.PAYLOAD] * 8, options=opt)
    st = lambda i: i.stereo and not i.rhythm; dropped = {i.id: [z for z in i.zones if not i.rhythm and not any(z in w[3] for w in card_waves(i))] for i in ins}
    need = list(dict.fromkeys((z.asset, st(i)) for i in ins for z in i.zones if z not in dropped[i.id])); preps = {}
    for n, k in enumerate(need):
        if not progress(n, len(need)): raise InterruptedError("Cancelled")
        try: q = _prepare(p, p.assets[k[0]], opt, issues, k[1])
        except (OSError, ValueError) as e: issues.append(Issue("error", p.assets[k[0]].name, f"Could not be prepared: {e}")); q = None
        preps[k] = q
    # one gain per linked group keeps the balance inside every instrument
    group = {k: k for k in need}
    def top(k):
        while group[k] != k: k = group[k]
        return k
    for i in ins:
        ks = [(z.asset, st(i)) for z in i.zones if z not in dropped[i.id]]
        for k in ks[1:]: group[top(k)] = top(ks[0])
    for g in {top(k) for k in need}:
        qs = [q for k in need if top(k) == g and preps[k] for q in preps[k].values()]; pk = max((_playback_peak(q.x, q.loop) for q in qs), default=0)
        if pk > CEILING:
            f = CEILING / pk
            for q in qs: q.x = q.x * f; q.gain_db = db(f)
            issues.append(Issue("note", ", ".join(q.name for q in qs[:3]) + (f" and {len(qs) - 3} more" if len(qs) > 3 else ""), f"Turned down {-db(f):.1f} dB together so the synth does not clip."))
    waves, order, seen, use, owners = [], [], {}, [], []      # owners[n]: every project sound stored as card sample n
    for i in ins:
        layers = card_waves(i); real = len(card_layers(i))
        if not layers: issues.append(Issue("error", i.name, "The instrument has no zones.")); continue
        if odd := p.odd_effects(i): issues.append(Issue("warning", i.name, f"{len(odd)} sound{'s have' if len(odd) != 1 else ' has'} different effects from the rest: {', '.join(p.assets[k].name for k in odd[:3])}. Open Dry effects to make them the same."))
        if i.rhythm:
            n = len(i.zones) - len(layers); out = [note_name(z.lo) for _, _, _, (z,), _, _ in layers if not 35 <= z.lo <= 98]
            if n: issues.append(Issue("warning", i.name, f"A Rhythm Set plays one sound per key, so {n} softer layer{'s' * (n != 1)} stayed off the card. The hardest hit is used."))
            if out: issues.append(Issue("warning", i.name, f"A Rhythm Set covers B1 to D7, so these keys will not play: {', '.join(out)}."))
        elif i.stereo:
            A = [p.assets[z.asset] for z in i.zones]; n = real - 2
            if n > 0: issues.append(Issue("warning", i.name, f"A stereo patch has room for 2 strengths, so the {n} between the softest and the hardest stayed off the card. Untick Stereo to use up to 4 in mono."))
            if all(a.channels < 2 or a.recipe.channels != "keep" for a in A): issues.append(Issue("warning", i.name, "Stereo is on, but every sound is mono or set to mono under Edits, so both sides are the same."))
            elif sorted(map(match, A))[len(A) // 2] >= WIDE: issues.append(Issue("warning", i.name, "Left and right are nearly the same here. Mono would sound almost identical and use half the space."))
            else: issues.append(Issue("note", i.name, f"Stereo: {len(layers)} waves, left and right for each strength. Each needs its own patch tone, panned left or right."))
        elif len(layers) > 4: issues.append(Issue("warning", i.name, f"{len(layers)} velocity layers, but one patch can switch between only 4."))
        elif len(layers) > 1: issues.append(Issue("note", i.name, f"Card waves cannot switch by velocity, so this became {len(layers)} waves. The report lists the velocity range to set for each patch tone."))
        for w in layers:
            key, v0, v1, zs, side, _ = w; zs = sorted(zs, key=lambda z: z.lo); nm = wave_name(p, i, w, len(layers))
            over = next(((a, b) for a, b in zip(zs, zs[1:]) if b.lo <= a.hi), None)
            if over: issues.append(Issue("error", i.name, f"{p.assets[over[0].asset].name} and {p.assets[over[1].asset].name} overlap at {note_name(over[1].lo)}.")); continue
            if len(zs) > image.MAX_ZONES: issues.append(Issue("error", i.name, f"{len(zs)} zones, but a card wave holds 16. Split it into two instruments.")); continue
            if not i.rhythm and any(z.lo > a.hi + 1 for a, z in zip(zs, zs[1:])) or not i.rhythm and (zs[0].lo > 0 or zs[-1].hi < 127): issues.append(Issue("note", i.name, "Unmapped keys are covered by the nearest sound above, or below at the top. Card waves always span all keys."))
            table, info = [], []
            for j, z in enumerate(zs):
                q = preps.get((z.asset, st(i))); q = q and (q.get(side) or q[""])      # a mono sound serves both sides
                if not q: continue
                if i.rhythm: q = replace(q, root=60 + 12 * q.half, fine=1024, expected=None)      # a Rhythm Set at C4 plays it at its own pitch
                elif i.drum and not p.assets[z.asset].recipe.pitched: q = replace(q, root=z.lo + 12 * q.half)
                elif not p.assets[z.asset].recipe.pitched: q = replace(q, root=z.lo + 12 * q.half)
                sg = _signature(q)
                if sg not in seen: seen[sg] = len(order); order.append(q); owners.append(set())
                owners[seen[sg]].add((z.asset, side))
                hi = 127 if j == len(zs) - 1 else z.hi
                table.append((hi, seen[sg])); info.append((z.lo, z.hi, z.asset, seen[sg]))
                if z.hi - (q.root - (q.fine - 1024) / 1024) > 24.01 and z.hi < 127: issues.append(Issue("warning", i.name, f"{q.name} is stretched more than 2 octaves up. The synth may not reach the top keys."))
            waves.append(image.Wave(nm, table)); use.append(dict(instrument=i.name, id=i.id, layer=key, side=side, wave=nm, lovel=v0, hivel=v1, zones=info))
    names = [w.name for w in waves]
    for n in sorted({n for n in names if names.count(n) > 1}): issues.append(Issue("warning", n, "Two waves share this name on the card. Give one a different card name."))
    if len(waves) > image.MAX_WAVES: issues.append(Issue("error", "Card", f"{len(waves)} waves, but a card holds {image.MAX_WAVES}."))
    small = list(dict.fromkeys(q.asset for q in order if q.half))
    if small: issues.append(Issue("note", "Card", f"{len(small)} sound{'s' * (len(small) != 1)} stored at half rate to save space. The report shows their root an octave higher, which is correct."))
    # identical audio is stored once even when root or tuning differ
    audio, au = {}, []
    for q in order: h = hashlib.sha256(q.x.tobytes() + repr(q.loop).encode()).hexdigest(); audio.setdefault(h, len(audio)); au.append(audio[h])
    first = [au.index(k) for k in range(len(audio))]; sizes = [-(-len(order[k].x) // 32) * 32 for k in first]
    for k, s in zip(first, sizes):
        if s > image.PAYLOAD: issues.append(Issue("error", order[k].name, f"Needs {s / 1024:,.0f} KB, but one sound can use at most 992 KB (31.7 s). Trim it or loop it earlier."))
    np_ = len(p.patches) if opt.patches else 0
    if np_ > image.MAX_PATCHES: issues.append(Issue("error", "Card", f"{np_} patches, but a card holds {image.MAX_PATCHES}."))
    if opt.patches and np_: issues.append(Issue("warning", "Card", f"{np_} patches are stored on the card itself. This is experimental and untested on an XP-30; keep the SYX bank as the main copy."))
    if opt.number in OFFICIAL: issues.append(Issue("error" if opt.number in BUILT_IN else "warning", "Card", f"Board number {opt.number} belongs to a Roland board" + (" built into the XP-30, so patches would play the wrong waves. Choose another number." if opt.number in BUILT_IN else ". Choose another if you own that board.")))
    addr, free = image.allocate(sizes, len(order), len(waves), np_); miss = [order[k].name for k, a in zip(first, addr) if a is None and -(-len(order[k].x) // 32) * 32 <= image.PAYLOAD]
    if miss: issues.append(Issue("error", "Card", f"The card is full. {len(miss)} sound{'s do' if len(miss) != 1 else ' does'} not fit: " + ", ".join(miss[:5]) + (" and more" if len(miss) > 5 else "") + "."))
    return dict(issues=issues, preps=order, waves=waves, use=use, owners=owners, audio=au, addresses=addr, sizes=sizes, free=free, options=opt,
                tables=image.table_bytes(len(order), len(waves), np_))


def build(p, path=None, opt=None, progress=lambda i, n: True, instruments=None):
    """Encode, assemble, then verify the finished bytes. Nothing is left at `path` unless every check passes."""
    opt = opt or Options(); d = plan(p, opt, lambda i, n: progress(i, n * 3), instruments); issues = d["issues"]
    if any(i.level == "error" for i in issues): raise CardError(issues)
    order, enc, samples = d["preps"], {}, []
    for n, q in enumerate(order):
        if not progress(len(order) + n, len(order) * 3): raise InterruptedError("Cancelled")
        k = d["audio"][n]
        if k not in enc: enc[k] = encode(q.x, q.loop)
        samples.append(image.Sample(enc[k][0], enc[k][1], q.loop, q.root, q.fine, d["addresses"][k]))
    d["patches"] = []
    if opt.patches:
        from ..patch.cardtable import pack
        for q in p.patches.values():
            com, ton, bad = resolve(q, d["use"], opt.number); bad += problems(com, ton)
            if bad: issues.append(Issue("error", q.name, "Patch: " + "; ".join(bad[:3]) + "."))
            else: d["patches"].append((com, ton))
        if any(i.level == "error" for i in issues): raise CardError(issues)
    blob = image.scramble(image.assemble(samples, d["waves"], opt.date or date.today().isoformat(), opt.number, [pack(*q) for q in d["patches"]] if d["patches"] else []))
    tmp = None
    try:
        if path:
            tmp = str(path) + ".part"
            with open(tmp, "wb") as f: f.write(blob); f.flush(); os.fsync(f.fileno())
            blob = Path(tmp).read_bytes()          # verify what is really on disk
        card = reader.read(blob); rows = verify(p, d, card, issues, lambda i: progress(len(order) * 2 + i, len(order) * 3), instruments)
        if any(i.level == "error" for i in issues): raise CardError(issues)
        rep = report(d, card, rows, blob, issues)
        if path:
            os.replace(tmp, path); tmp = None; base = str(path).removesuffix(".bin")
            Path(base + ".report.json").write_text(json.dumps(rep, indent=1), "utf-8"); Path(base + ".report.txt").write_text(report_text(rep), "utf-8")
        return rep, card
    finally:
        if tmp and os.path.exists(tmp): os.remove(tmp)


def verify(p, d, card, issues, step=lambda i: True, instruments=None):
    bad = lambda w, t: issues.append(Issue("error", w, "Verification failed: " + t)); rows = []
    if len(card.samples) != len(d["preps"]) or len(card.waves) != len(d["waves"]): bad("Card", "the tables read back with the wrong size"); return rows
    spans = sorted({(s.start, s.end) for s in card.samples})
    if any(b[0] <= a[1] for a, b in zip(spans, spans[1:])) or spans[-1][1] >= len(card.plain) - card.tables: bad("Card", "sounds overlap each other or the tables")
    held = sum(-(-(b - a + 1) // 32) * 32 for a, b in spans); tab = -(-card.tables // 32) * 32
    if held + tab + sum(d["free"]) != image.PAYLOAD * 8: bad("Card", "used and free space do not add up to the card's size")
    if card.number != d["options"].number: bad("Card", "the board number did not read back")
    if [list(map(list, (c, *t))) for c, t in card.patches] != [list(map(list, (c, *t))) for c, t in d["patches"]]: bad("Card", "the stored patches did not read back exactly")
    for i, (q, s) in enumerate(zip(d["preps"], card.samples)):
        if not step(i): raise InterruptedError("Cancelled")
        v = card.decode(s); t = q.x * FULL; row = dict(name=q.name, half_rate=q.half, effects=rack.describe(p.assets[q.asset].recipe.fx), frames=s.frames, bytes=-(-s.frames // 32) * 32, gain_db=round(q.gain_db, 2), root=note_name(s.root), tune_cents=round((s.fine - 1024) / 10.24, 1), mode=reader.MODES[s.mode], start=f"{s.start:06X}", loop_start=f"{s.loop:06X}", end=f"{s.end:06X}", block=(s.start >> 20) + 1)
        if s.start >> 20 != s.end >> 20 or s.start & 0xFFFFF < image.HEAD or s.start % 32: bad(q.name, "the sound is not placed inside one block")
        if len(v) != len(t): bad(q.name, "wrong length"); continue
        err = v - t; m = slice(0, max(1, len(t) - 320)) if q.loop else slice(None); n = float((err[m] ** 2).mean()); sp = float((t[m] ** 2).mean())
        row["max_error"] = round(float(np.abs(err[m]).max()) / FULL * 100, 3); row["rms_error_db"] = round(10 * math.log10(max(n, 1e-9) / FULL ** 2), 1)
        row["snr_db"] = round(10 * math.log10(sp / max(n, 1e-9)), 1) if sp > 0 else None
        if row["snr_db"] is not None and row["snr_db"] < 30: issues.append(Issue("warning", q.name, f"Only {row['snr_db']:.0f} dB between sound and encoding noise. Very bright or very quiet sounds can hiss."))
        if np.abs(v).max() > FULL: bad(q.name, "the decoded level is out of range")
        if s.mode == 0:
            ls = s.loop - s.start; row.update(loop=[ls, len(v) - 1], loop_drift=int(v[-1] - v[ls - 1]), same_exponent=card.exponent(s.loop) == card.exponent(s.end))
            if (ls, len(v) - 1) != tuple(q.loop): bad(q.name, "the loop points moved")
            if row["loop_drift"]: bad(q.name, "the loop does not return to its starting level")
            if not row["same_exponent"]: bad(q.name, "the loop start and end use different step sizes")
            L = len(v) - ls; sim = card.play_steps(s, len(v) + 200 * min(L, 4000) if L <= 4000 else len(v) + 3 * L); want = np.concatenate([v, np.resize(v[ls:], len(sim) - len(v))])
            row["loops_simulated"] = (len(sim) - len(v)) // L
            if not np.array_equal(sim, want): bad(q.name, "the loop drifts when stepped like the sound chip")
            x = v / FULL; l = smartloop.measure(x, RATE, ls, len(x), None, False); row["seam_step_pct"] = round(l.metrics["jump"] * 100, 2)
            # normal step at the join compared with the biggest natural step nearby
            near = np.abs(np.diff(x[-4096:])).max(); join = abs(x[ls] - x[-1])
            if join > 1.5 * near + 2e-3: issues.append(Issue("warning", q.name, "The loop may click on the card. Set the sound to 32 kHz mono and run Find loops again."))
        elif v[-1] or s.mode != 2: bad(q.name, "the one-shot does not end in silence")
        if q.expected is not None:
            f = find_pitch(v / FULL, RATE)
            want = q.expected
            if f["f0"]:
                a4 = p.settings["a4"]; got = 69 + 12 * math.log2(f["f0"] / a4); off = (got - s.pitch) * 100; row["tuning_error_cents"] = round(off, 1)
                src = p.assets[q.asset].analysis["pitch"]; meant = (69 + 12 * math.log2(src.get("yin", src["f0"]) / a4) + 12 * q.half - want + rack.moved(p.assets[q.asset].recipe.fx)) * 100      # the user may have detuned on purpose
                if any(s_["fx"] in ("octave", "harmonizer") for s_ in rack.sounding(p.assets[q.asset].recipe.fx).get("slots", [])): meant = off      # added notes hide the main one from the pitch check
                if q.side:                  # each side has its own overtones: compare it with itself before encoding
                    own = find_pitch(q.x, RATE)["f0"]; meant = (69 + 12 * math.log2(own / a4) - want) * 100 if own else off
                gap = (off - meant + 600) % 1200 - 600      # the detector may pick another octave of a rich sound; the stored root itself is checked exactly below
                if abs(gap) > 8: issues.append(Issue("warning", q.name, f"Tuning measured on the card differs from the original by {gap:+.0f} cents. Check it by ear."))
            if abs(s.pitch - want) > .002: bad(q.name, "the root or tuning changed")
        rows.append(row)
    for w, (u, cw) in enumerate(zip(d["use"], card.waves)):
        if cw.name != u["wave"].rstrip(): bad(u["wave"], "the wave name changed")
        for lo, hi, asset, _ in u["zones"]:
            for key in range(lo, hi + 1):
                s = card.lookup(w, key)
                if s is None or (asset, u["side"]) not in d["owners"][s]: bad(u["wave"], f"key {note_name(key)} plays the wrong sound"); break
        if any(card.lookup(w, k) is None for k in range(128)): bad(u["wave"], "some keys have no sound")
    # every key at every velocity must reach the sound the instrument intends
    for i in (instruments or p.instruments.values()):
        if not i.on_card: continue
        name = i.name
        if i.rhythm: continue                    # one wave per drum, already checked above
        us = [(n, u) for n, u in enumerate(d["use"]) if u["id"] == i.id]
        for z in [z for z in i.zones if any(z in w[3] for w in card_waves(i))]:
            for vel in {z.lovel, z.hivel, (z.lovel + z.hivel) // 2}:
                hit = [(n, u["side"]) for n, u in us if u["lovel"] <= vel <= u["hivel"]]
                if not all(any(s == side and all((z.asset, s) in d["owners"][card.lookup(n, k)] for k in (z.lo, z.hi)) for n, s in hit) for side in (SIDES if i.stereo else ("",))): bad(name, f"velocity {vel} does not reach {p.assets[z.asset].name}"); break
    return rows


def report(d, card, rows, blob, issues):
    cap = image.PAYLOAD * 8; free = sum(d["free"]); audio = sum(d["sizes"])
    snr = [r["snr_db"] for r in rows if r.get("snr_db") is not None]; loops = [r for r in rows if "loop" in r]; tuned = [abs(r["tuning_error_cents"]) for r in rows if "tuning_error_cents" in r]
    checks = [("Compression", f"{len(rows)} sounds decoded and compared with their source" + (f"; worst {min(snr):.0f} dB, middle {np.median(snr):.0f} dB signal to noise" if snr else "")),
              ("Loop points", f"{len(loops)} loops at the exact frames intended, total drift 0, matching step sizes at both ends" + (f"; each stepped {min(r['loops_simulated'] for r in loops)} or more times like the chip" if loops else "")),
              ("Addresses", f"{len({r['start'] for r in rows})} stored sounds, each inside one 1 MB block, none overlapping a header, a table or each other"),
              ("Lengths", "every sound reads back at its exact length"), ("Root and tuning", f"all roots and fine tunes read back" + (f"; pitch measured on {len(tuned)} decoded sounds, worst {max(tuned):.1f} cents from its root" if tuned else "")),
              ("Key and velocity map", f"all 128 keys of {len(card.waves)} waves, and every velocity layer, reach the intended sound"), ("Capacity", f"{(cap - free) / 1024:,.0f} KB used + {free / 1024:,.0f} KB free = {cap / 1024:,.0f} KB"),
              ("Card patches", f"{len(card.patches)} read back exactly" if card.patches else "none stored (use the SYX bank)")]
    return dict(app=__version__, verified=True, checks=[dict(name=a, passed=True, detail=b) for a, b in checks], board_number=card.number, card_patches=len(card.patches), hardware_tested=False, bin_sha256=hashlib.sha256(blob).hexdigest(), bin_bytes=len(blob), byte_sum=f"0x{sum(np.bincount(np.frombuffer(blob, np.uint8), minlength=256) * np.arange(256)):08X}",
                card_id=card.card_id, date=card.date, usable_bytes=cap, audio_bytes=audio, table_bytes=card.tables, free_bytes=free, largest_free_block=max(d["free"]), used_percent=round(100 * (cap - free) / cap, 1),
                options=asdict(d["options"]), wav_only_effects="none included", samples=rows,
                waves=[dict(number=n + 1, name=w.name, instrument=u["instrument"], velocity=[u["lovel"], u["hivel"]], side=u["side"], zones=[dict(low=note_name(a), high=note_name(b), sample=d["preps"][s].name) for a, b, s in w.zones]) for n, (w, u) in enumerate(zip(card.waves, d["use"]))],
                messages=[asdict(i) for i in issues])


def report_text(r):
    L = ["HOLLEY SR-JV80 SOUND BUILDER - CARD REPORT", "", f"App version    {r['app']}", f"BIN size       {r['bin_bytes']:,} bytes", f"SHA-256        {r['bin_sha256']}", f"Byte sum       {r['byte_sum']}", f"Card ID, date  {r['card_id']}, {r['date']}", f"Board number   {r['board_number']} (patches must use the same number)",
         f"Space used     {r['used_percent']}% ({(r['usable_bytes'] - r['free_bytes']) / 1024:,.0f} of {r['usable_bytes'] / 1024:,.0f} KB)", f"Space free     {r['free_bytes'] / 1024:,.0f} KB, largest single piece {r['largest_free_block'] / 1024:,.0f} KB",
         "", "Software checks: PASSED. The finished file was read back and decoded by separate code.", *[f"  PASS  {c['name']}: {c['detail']}" for c in r["checks"]], "Hardware: NOT TESTED. The format is community reverse-engineered, not published by Roland.", "", "WAVES (numbers are the order on the card)"]
    for w in r["waves"]:
        v = "" if w["velocity"] == [1, 127] else f"   set the patch tone's velocity range to {w['velocity'][0]}-{w['velocity'][1]}"
        v += f"   pan the tone hard {w['side']}" if w.get("side") else ""
        L.append(f"  {w['number']:03d}  {w['name']:<12} from {w['instrument']}{v}"); L += [f"         {z['low']:>4} to {z['high']:<4} {z['sample']}" for z in w["zones"]]
    L += ["", "SOUNDS", f"  {'Name':<28}{'KB':>6} {'Mode':<13}{'Root':<5}{'Tune':>6}{'Noise':>8}{'Drift':>7}{'Pitch error':>13}"]
    for s in r["samples"]: L.append(f"  {(s['name'] if len(s['name']) < 28 else s['name'][:24] + '.' + s['name'][-2:]):<28}{s['bytes'] / 1024:>6.0f} {s['mode'] + (' 1/2' if s.get('half_rate') else ''):<13}{s['root']:<5}{s['tune_cents']:>+6.1f}{('-%.0f dB' % s['snr_db']) if s['snr_db'] is not None else '':>8}{s.get('loop_drift', ''):>7}{('%+.1f cents' % s['tuning_error_cents']) if 'tuning_error_cents' in s else '':>13}")
    L += ["", "ADDRESSES (hexadecimal, unscrambled)", f"  {'Name':<28}{'Block':>5} {'Start':>7}{'Loop':>8}{'End':>8}{'Frames':>9}{'Max error':>11}"]
    for s in r["samples"]: L.append(f"  {(s['name'] if len(s['name']) < 28 else s['name'][:24] + '.' + s['name'][-2:]):<28}{s['block']:>5} {s['start']:>7}{s['loop_start']:>8}{s['end']:>8}{s['frames']:>9,}{s['max_error']:>10.2f}%")
    L += ["", "MESSAGES"] + ([f"  {m['level'].upper():<8}{m['where']}: {m['text']}" for m in r["messages"]] or ["  None"]); L += ["", ("The card holds waves only. Load the SYX patches, or edit a user patch and choose the expansion slot's wave group and a wave number above." if not r["card_patches"] else f"The card also holds {r['card_patches']} patches. This is experimental; the SYX bank is the main copy."), "Chorus, reverb and delay are not in these samples; use the synth's own.", ""]
    return "\n".join(L)
