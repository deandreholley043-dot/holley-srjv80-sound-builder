"""Piano set-up in one step: pitch, loops, velocity layers, key map and patch."""
from __future__ import annotations
from collections import Counter
import re, uuid

MAX_NOTES = 16
MARKS = {"ppp": 0, "pp": 1, "p": 2, "mp": 3, "mf": 4, "f": 5, "ff": 6, "fff": 7, "soft": 1, "quiet": 1, "medium": 3, "med": 3, "mid": 3, "hard": 6, "loud": 6}
NOTE = re.compile(r"(?i)(?:^|[^a-z])([a-g])(#|s|b)?(-?\d)(?![0-9])")


def strike_order(group):
    """Softest first: by a strength written in the names, else by how loud the strike is, else by name."""
    if len(group) < 2: return group
    def mark(n):
        m = re.search(r"(?i)(?:v|vel|velocity)[ _-]?(\d{1,3})(?!\d)", n)
        if m: return int(m[1])
        w = [MARKS[x] for x in re.split(r"[^a-z]+", n.lower()) if x in MARKS]; return w[-1] if w else None
    M = [mark(a.name) for a in group]
    if None not in M and len(set(M)) == len(M): return [a for _, a in sorted(zip(M, group), key=lambda q: q[0])]
    P = [a.analysis.get("levels", {}).get("peak_db", 0) for a in group]
    return sorted(group, key=lambda a: a.analysis["levels"]["peak_db"]) if max(P) - min(P) >= 1.5 else sorted(group, key=lambda a: a.name)


def family(name):
    """The name without its note and strength: "Piano C3 soft" and "Piano C4 hard" belong together."""
    s = NOTE.sub(" ", name); s = re.sub(r"(?i)(?:v|vel|velocity)[ _-]?\d{1,3}(?!\d)", " ", s); return " ".join(w for w in re.split(r"[^a-z0-9]+", s.lower()) if w and w not in MARKS)


def card_title(name, used):
    """Up to 12 characters from the end of a long name, where the sound itself is usually named, and not used yet."""
    out = ""
    for w in reversed(name.split()):
        if len(out) + len(w) + bool(out) > 12:
            if 0 < len(out) < 8: out = f"{w} {out}"[:12].rstrip()        # "Tubular Bells" -> "Tubular Bell", not just "Bells"
            break
        out = f"{w} {out}".strip()
    base = out = out or name[-12:].strip(); n = 2
    while out.lower() in used: out = f"{base[:12 - len(str(n)) - 1].rstrip()} {n}"; n += 1
    used.add(out.lower()); return out


def split_families(assets):
    """Different sounds on the same note are different instruments, not velocity layers of one. -> [[assets]]"""
    G = {}
    for a in assets: G.setdefault(family(a.name), []).append(a)
    seen = {}
    for f, L in G.items():
        for r in {a.recipe.root for a in L}: seen.setdefault(r, set()).add(f)
    return list(G.values()) if any(len(v) > 1 for v in seen.values()) else [list(assets)]


RINGS = re.compile(r"(?i)bell|bels\b|chime|tine|glock|celest|vibe|vibra|marimba|xylo|gong|kalimba|crotale|triangle|music ?box")
STOPS = re.compile(r"(?i)piano|\bpno|rhodes|wurli|clav|harpsi|guitar|\be\.?p\b|keys\b")


def rings_on(name, harmonic):
    """After the key is released a bell keeps ringing and a piano stops. The name decides, else how even the overtones are."""
    return True if RINGS.search(name) else False if STOPS.search(name) else harmonic < .8


def named_note(name):
    m = next(reversed(list(NOTE.finditer(name))), None)          # the last one: "A-100 Organ C4"
    return None if not m else 12 * (int(m[3]) + 1) + {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}[m[1].lower()] + {"#": 1, "s": 1, "b": -1, None: 0}[m[2] and m[2].lower()]


def fix_roots(assets):
    """When most file names agree with the detected notes, use the name for the few that were missed. -> names changed"""
    N = {a.id: named_note(a.name) for a in assets}; votes = Counter(a.analysis["pitch"]["midi"] - N[a.id] for a in assets if N[a.id] is not None and a.analysis["pitch"]["midi"] is not None and a.analysis["pitch"]["pitched"])
    if not votes: return []
    off, n = votes.most_common(1)[0]; out = []
    if off % 12 or n < 3 or n < .6 * sum(votes.values()): return []
    for a in assets:
        if N[a.id] is None: continue
        want = N[a.id] + off; d = a.analysis["pitch"]
        if d["midi"] is None: a.recipe.cents = 0.0
        if (not a.recipe.pitched or a.recipe.root != want) and 0 <= want <= 127 and (d["midi"] is None or abs(d["midi"] - want) % 12 == 0): a.recipe.root = want; a.recipe.pitched = True; out.append(a.name)
    return out


def setup(p, ids, name, layers=3, progress=lambda i, n: True, stereo=None):
    """Prepare sounds as a piano. Returns everything to apply, so the caller can make it one undo step."""
    import copy
    from dataclasses import replace
    from .project import Instrument
    from .recipe import carry_loop, out_rate
    from .patch.model import from_instrument, make_layers
    A = [copy.deepcopy(p.assets[i]) for i in ids]; fixed = fix_roots(A); skip = [a.name for a in A if a.analysis["pitch"]["midi"] is None and a.name not in fixed and not a.recipe.pitched]; A = [a for a in A if a.name not in skip]
    if not A: raise ValueError("No pitch was found in those sounds. Set a root note in the analyzer first.")
    roots = sorted({a.recipe.root for a in A}); total = len(roots)
    if total > MAX_NOTES:          # one card wave holds 16 samples
        keep = {roots[round(i * (total - 1) / (MAX_NOTES - 1))] for i in range(MAX_NOTES)}; A = [a for a in A if a.recipe.root in keep]
    once = []; todo = []
    class Q: assets = {**p.assets, **{a.id: a for a in A}}; settings = p.settings
    from .project import Project
    from .stereo import advice, holds
    for a in A: a.kind = "piano"; a.recipe.pitched = True
    ins = Instrument(uuid.uuid4().hex[:12], name, Project.auto_map(Q, [a.id for a in A])); good, why = advice(Q, ins); ins.stereo = good if stereo is None else bool(stereo)
    for a in A:
        a.kind = "piano"; r = a.recipe; r.pitched = True
        if a.loop_state == "locked": continue
        old = copy.copy(r)
        if a.channels > 1 and r.channels == "keep" and not ins.stereo: r.channels = "average" if a.analysis["levels"].get("stereo_correlation", 1) >= 0 else "left"
        r.rate = 32000; carry_loop(old, r, a.frames, a.rate); r.loop_style, r.loop_start, r.loop_end, r.crossfade_ms = "oneshot", 0, 0, 0.0; a.loop_state = "none"; todo.append(a)
    from . import even
    zones = ins.zones = Project.auto_map(Q, [a.id for a in A]); ev = even.plan(p, Q.assets, zones, 1.0, lambda i, n: progress(i, 4 * n))      # before looping, so loops are found on the finished sound
    for a in A: a.recipe = ev["recipes"].get(a.id, a.recipe)
    for n, a in enumerate(todo):
        r = a.recipe
        if not progress(len(todo) + n * 3, len(todo) * 4): raise InterruptedError
        L = p.find_loops(a, r, "piano"); best = next((l for l in L if l.passed and l.style == "piano" and (not ins.stereo or holds(p, a, replace(r, loop_style="piano", loop_start=l.start, loop_end=l.end, crossfade_ms=round(l.crossfade / out_rate(r, a.rate) * 1000, 3)), True))), None)
        if best: r.loop_style, r.loop_start, r.loop_end, r.crossfade_ms, a.loop_state = "piano", best.start, best.end, round(best.crossfade / out_rate(r, a.rate) * 1000, 3), "passed"
        else: a.loop_state = "none"; once.append(a.name)
    q, n = from_instrument(Q, ins, p.settings["card_number"])
    if n == 1 and layers > 1: make_layers(q, 0, layers)
    return dict(assets=A, instrument=ins, patch=q, real_layers=n, fixed=fixed, skipped=skip, oneshot=once, stereo=ins.stereo, stereo_why=why, even=ev, notes=min(total, MAX_NOTES), found=total)
