"""A report the user can attach in a chat with Claude: what the app decided, what the user changed, and how each sound was rated.

Nothing is sent anywhere. The app only writes ZIP files. `python -m holley.feedback report.zip` reruns the reported sounds on the current code and
lists every decision that came out differently, so a change can be judged on the same recordings.
"""
from __future__ import annotations
from dataclasses import replace
from datetime import date
from pathlib import Path
import json, os, platform, sys, tempfile, zipfile
from . import __version__
from .analysis import levels, note_name
from .project import Project, ProjectError, safe_name, sha256
from .recipe import DSP_VERSION, Recipe, out_rate, publish_audio

RATINGS = {"": "Not rated", "good": "Good", "clicks": "Clicks or pops", "pitch": "Wrong pitch", "loop": "Bad loop", "dull": "Too dull", "noise": "Noisy or distorted", "level": "Too quiet or loud", "other": "Something else"}
FORMAT, PART = 1, 25_000_000          # a chat takes files of limited size, so a large report becomes several
TEXT = """Holley SR-JV80 Sound Builder: sample report

Attach every part in a chat with Claude and ask it to improve the software with this report.

report.json   what the app decided, what was changed by hand, ratings and notes
sounds/       the untouched recordings, if they were included

Folder names from your computer are not included.
"""


def _loop(l, rate): return dict(start=int(l.start), end=int(l.end), start_s=round(l.start / rate, 4), end_s=round(l.end / rate, 4), style=l.style, crossfade=int(l.crossfade), passed=bool(l.passed), failures=list(l.failures), metrics={k: None if v is None else float(v) for k, v in l.metrics.items()})


def decide(p: Project, a):
    """What the current code would choose for this recording by itself, with the user's trim, rate and effects left in place."""
    k, h = a.analysis["kind"], a.analysis["pitch"]; r = Recipe.from_dict(a.recipe.to_dict()); r.loop_style, r.loop_start, r.loop_end, r.crossfade_ms = "oneshot", 0, 0, 0.0
    if h["pitched"]: r.root, r.cents, r.pitched = h["midi"], round(h["cents"], 1), True
    else: r.pitched = False
    return dict(kind=k["kind"], kind_reason=k.get("reason", ""), pitched=bool(h["pitched"]), root=int(h["midi"]) if h["pitched"] else None, cents=round(float(h["cents"]), 1) if h["pitched"] else None, confidence=round(float(h["confidence"]), 3),
                loops=[_loop(l, out_rate(r, a.rate)) for l in p.find_loops(a, r, kind=k["kind"])])


def changes(auto, a):
    """The decisions the user did not keep, in words."""
    r, out = a.recipe, []; rate = out_rate(r, a.rate); best = next((l for l in auto["loops"] if l["passed"]), None)
    if a.sound_kind != auto["kind"]: out.append("sound type")
    if r.pitched != auto["pitched"] or r.pitched and abs(r.root + r.cents / 100 - auto["root"] - auto["cents"] / 100) > .1: out.append("root or tuning")
    if r.looped and not best: out.append("loop added")
    elif best and not r.looped: out.append("loop not used")
    elif best and (abs(r.loop_start - best["start"]) > .005 * rate or abs(r.loop_end - best["end"]) > .005 * rate): out.append("loop moved")
    if r.trim_start or r.trim_end: out.append("trimmed")
    if r.gain_db: out.append("gain")
    if a.recipe.fx: out.append("effects")
    return out


def describe(p: Project, a):
    r = a.recipe; rate = out_rate(r, a.rate); auto = decide(p, a); y, loop = publish_audio(p.processed(a), r); c = p.check_loop(a); n = loop[1] if loop else len(y); n = (n + 1) // 2 if a.half_rate else n
    return dict(name=a.name, category=a.category, sha256=a.sha256, rating=a.rating, rating_text=RATINGS.get(a.rating, a.rating), note=a.note, source=dict(rate=a.rate, channels=a.channels, bits=a.bits, frames=a.frames), analysis=a.analysis,
                app_chose=auto, user_has=dict(kind=a.sound_kind, loop_state=a.loop_state, recipe=r.to_dict(), half_rate=a.half_rate, loop_check=_loop(c, rate) if c else None, levels=levels(y, rate), card_kb=round((n + 47) // 32 * 32 / 1024, 1)),
                changed=changes(auto, a), keys=[dict(instrument=i.name, low=z.lo, high=z.hi, vel_low=z.lovel, vel_high=z.hivel) for i in p.instruments.values() for z in i.zones if z.asset == a.id])


def _plain(v): return v.item() if hasattr(v, "item") else v.tolist() if hasattr(v, "tolist") else str(v)


def split(p: Project, ids, audio=True):
    """Sounds grouped so that every part stays under the size limit. A single larger recording gets a part of its own."""
    parts, size = [[]], 0
    for i in ids:
        n = p.path(p.assets[i]).stat().st_size if audio else 0
        if parts[-1] and size + n > PART: parts.append([]); size = 0
        parts[-1].append(i); size += n
    return parts


def write(p: Project, ids, folder, comment="", audio=True, progress=lambda i, n: True):
    """-> list of ZIP paths. Every part is read back before it gets its final name."""
    ids = [i for i in ids if i in p.assets and p.path(p.assets[i]).exists()]
    if not ids: raise ProjectError("There are no sounds to report")
    P = split(p, ids, audio); base = f"Holley report {safe_name(p.name)} {date.today().isoformat()}"; done, tmp, n = [], [], 0; common = dict(format=FORMAT, app=__version__, dsp=DSP_VERSION, system=f"{platform.system()} {platform.release()}", parts=len(P), sounds_total=len(ids), comment=comment.strip(), a4=p.settings["a4"], has_audio=audio)
    try:
        for k, part in enumerate(P):
            rows = []; f = Path(folder) / (base + (f" part {k + 1} of {len(P)}" if len(P) > 1 else "") + ".zip"); t = f.with_suffix(".part"); tmp.append((t, f))
            with zipfile.ZipFile(t, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for i in part:
                    if not progress(n, len(ids)): raise InterruptedError("Cancelled")
                    a = p.assets[i]; n += 1; d = describe(p, a); d["number"] = n
                    if audio: d["file"] = f"sounds/{n:03d} {safe_name(a.name)}.wav"; z.write(p.path(a), d["file"])
                    rows.append(d)
                z.writestr("report.json", json.dumps(dict(common, part=k + 1, sounds=rows), indent=1, default=_plain)); z.writestr("READ ME.txt", TEXT)
            if len(read(t)["sounds"]) != len(part): raise ProjectError("The report did not read back correctly")
        for t, f in tmp: os.replace(t, f); done.append(f)
        return done
    finally:
        for t, _ in tmp: t.unlink(missing_ok=True)


def read(path):
    with zipfile.ZipFile(path) as z:
        if z.testzip(): raise ProjectError("The report is damaged")
        d = json.loads(z.read("report.json"))
    if d.get("format") != FORMAT: raise ProjectError("This report was made by a different version of the app")
    return d


def load(paths, folder):
    """Rebuild the reported sounds as a project -> (project, [(asset, reported row)])."""
    p = Project.create(folder); out = []
    for path in paths:
        d = read(path); p.settings["a4"] = d["a4"]
        if not d["has_audio"]: raise ProjectError("This report has no recordings, so it cannot be run again")
        with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as T:
            for s in d["sounds"]:
                f = Path(T) / "sound.wav"; f.write_bytes(z.read(s["file"]))
                if sha256(f) != s["sha256"]: raise ProjectError(f"{s['name']} is not the reported recording")
                a = p.import_wav(f, name=s["name"]); u = s["user_has"]; a.recipe = Recipe.from_dict(u["recipe"]); a.loop_state, a.half_rate, a.rating, a.note = u["loop_state"], u["half_rate"], s["rating"], s["note"]; a.kind = u["kind"] if u["kind"] != a.analysis["kind"]["kind"] else ""; out.append((a, s))
    return p, out


def compare(p, pairs):
    """Decisions of the current code against those in the report -> [(name, rating, what differs)]"""
    rows = []
    for a, s in pairs:
        old, new = s["app_chose"], decide(p, a); w = []; rate = out_rate(a.recipe, a.rate)
        if old["kind"] != new["kind"]: w.append(f"type {old['kind']} -> {new['kind']}")
        if (old["root"], old["pitched"]) != (new["root"], new["pitched"]): w.append(f"root {note_name(old['root']) if old['pitched'] else 'none'} -> {note_name(new['root']) if new['pitched'] else 'none'}")
        b = [next((l for l in q["loops"] if l["passed"]), None) for q in (old, new)]; say = lambda l: f"{l['start_s']:.3f}-{l['end_s']:.3f} s" if l else "none"
        if bool(b[0]) != bool(b[1]) or b[0] and max(abs(b[0][k] - b[1][k]) for k in ("start", "end")) > .001 * rate: w.append(f"loop {say(b[0])} -> {say(b[1])}")
        rows.append((s["name"], RATINGS.get(s["rating"], s["rating"]), w))
    return rows


def main(argv):
    if not argv: print("Usage: python -m holley.feedback report.zip [more parts]"); return 2
    with tempfile.TemporaryDirectory() as T:
        p, pairs = load(argv, Path(T) / "report.holley"); rows = compare(p, pairs)
        for n, r, w in rows: print(f"{n:<34} {r:<20} {'; '.join(w) or 'same'}")
        print(f"{sum(bool(w) for *_, w in rows)} of {len(rows)} sounds changed")
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
