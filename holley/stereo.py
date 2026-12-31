"""Stereo instruments: a card wave is mono, so left and right become two waves, played by two tones panned apart."""
from __future__ import annotations
from dataclasses import replace

RIGHT = 1000                       # added to a layer number for its right-hand wave
SIDES = {"left": 0, "right": 1}
WIDE = .98                         # left/right match below this = a real difference between the sides (about -20 dB)
MONO_KINDS = {"bass": "Bass is steadier in mono", "single_cycle": "A single-cycle wave has no width to keep", "drum": "A Rhythm Set plays one mono wave per key"}


def match(a): return a.analysis["levels"].get("stereo_correlation", 1.0) if a.channels > 1 else 1.0
def side_of(key): return "right" if key >= RIGHT else "left"


def advice(p, ins):
    """-> (worth it, why) from the recordings themselves, not from the file format."""
    from .card.build import card_layers
    from .patch.model import kind_of
    A = [p.assets[z.asset] for z in ins.zones if z.asset in p.assets]
    if not A: return False, "This instrument has no sounds yet"
    k = kind_of(p, ins)
    if ins.rhythm or ins.drum: return False, MONO_KINDS["drum"]
    if all(a.channels < 2 for a in A): return False, "These are mono recordings"
    m = sorted(match(a) for a in A)[len(A) // 2]
    if m >= WIDE: return False, f"Left and right are nearly the same ({int(max(0, m) * 100)}% match), so stereo would only use twice the space"
    if k in MONO_KINDS: return False, MONO_KINDS[k]
    n = len(card_layers(ins))
    if n > 2: return False, f"Real stereo, but {n} strengths fit a patch only in mono. Stereo has room for 2"
    return True, f"Real stereo ({max(0, m) * 100:.0f}% match between the sides)"


def sound(p, a, on):
    """Recipe and loop state for a sound in a stereo (or mono) instrument. Its loop must hold on each side."""
    r = replace(a.recipe)
    if on and a.channels > 1 and r.channels == "average": r.channels = "keep"
    if a.channels < 2 or not r.looped or a.loop_state != "passed": return r, a.loop_state
    if holds(p, a, r, on): return r, "passed"
    for l in p.find_loops(a, r):
        if not l.passed: continue
        from .recipe import out_rate
        t = replace(r, loop_style=l.style, loop_start=l.start, loop_end=l.end, crossfade_ms=round(l.crossfade / out_rate(r, a.rate) * 1000, 3))
        if holds(p, a, t, on): return t, "passed"
    return r, "review"


def holds(p, a, r, on):
    if r.channels != "keep" or a.channels < 2: C = [r.channels]
    else: C = ["left", "right"] if on else ["average"]
    return all((l := p.check_loop(a, replace(r, channels=c))) is not None and l.passed for c in C)


def prepare(p, instruments, on, progress=lambda i, n: True):
    """Slow part, safe to run in the background: nothing in the project changes. -> {asset: (recipe, loop state)}"""
    ids = list(dict.fromkeys(z.asset for i in instruments for z in i.zones if z.asset in p.assets)); out = {}
    for n, k in enumerate(ids):
        if not progress(n, len(ids)): raise InterruptedError("Cancelled")
        out[k] = sound(p, p.assets[k], on)
    return out


def switch(p, ins, on, made=None):
    """Turn stereo on or off and rebuild the tones that play this instrument. -> names of patches without room"""
    from .card.build import card_waves
    for k, (r, s) in (made or {}).items():
        if k in p.assets: p.assets[k].recipe = r; p.assets[k].loop_state = s
    if ins.stereo == on: return []
    ins.stereo = on; W = card_waves(ins); full = []
    for q in p.patches.values():
        if any(l and l[0] == ins.id for l in q.links) and not rebuild(q, ins, W, on): full.append(q.name)
    return full


def rebuild(q, ins, W, on):
    from .patch.params import blank_tone
    mine = sorted((i for i, l in enumerate(q.links) if l and l[0] == ins.id and l[1] < RIGHT), key=lambda i: q.t(i, "vel_lo"))
    other = [(list(q.tones[i]), q.links[i]) for i in range(4) if not (q.links[i] and q.links[i][0] == ins.id) and (q.tones[i][0] or q.links[i])]
    room = 4 - len(other); src = [(list(q.tones[i]), q.t(i, "vel_lo"), q.t(i, "vel_hi")) for i in mine]
    if not src or on and room < 2: return False
    left = [w for w in W if w[0] < RIGHT]; out = []
    if len(left) == 1:                                  # one recorded strength: keep the tone's own velocity ranges
        k = min(len(src), room // 2) if on else len(src)
        use = src if k == len(src) else [src[0]] if k == 1 else [src[0], src[-1]]
        if k == 1 and len(src) > 1: use = [(src[-1][0], src[0][1], src[-1][2])]
        elif k < len(src): c = (src[0][2] + 1 + src[-1][1]) // 2; use = [(src[0][0], src[0][1], c - 1), (src[-1][0], c, src[-1][2])]
        for t, lo, hi in use: out += [(t, lo, hi, 0, s) for s in (("left", "right") if on else ("",))]
    else:
        if on and room < 4: return False
        for n, w in enumerate(left[:room]):
            t = src[min(n, len(src) - 1)][0] if on and len(src) <= 2 else src[0 if n == 0 else -1][0] if on or len(src) < len(left) else src[n][0]
            out += [(t, w[1], w[2], w[0], s) for s in (("left", "right") if on else ("",))]
    for i in range(4):
        if i < len(out):
            t, lo, hi, n, s = out[i]; q.tones[i] = list(t); q.links[i] = [ins.id, n + RIGHT * (s == "right")]; q.tone(i, vel_lo=lo, vel_hi=hi, tone_pan={"left": 0, "right": 127}.get(s, 64))
            if s: q.tone(i, out=0, pan_rand=0, pan_alt=64, pan_kf=7)      # random or moving pan would pull the sides apart
        elif i - len(out) < len(other): t, l = other[i - len(out)]; q.tones[i], q.links[i] = t, l
        else: q.tones[i] = blank_tone(); q.tone(i, on=0); q.links[i] = None
    if on: q.set(struct12=0, struct34=0)                # other structures run one tone through the next and lose the sides
    return True
