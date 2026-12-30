"""Dry effects rack: an equalizer and up to eight ordered effects, stored in a sound's recipe.

The original recording is never changed. An empty or switched-off rack returns the very same samples. The same recording and
the same settings always give the same result, dither included.
"""
from __future__ import annotations
import copy, math, zlib
import numpy as np
from .catalog import ALL, GROUPS, LIST, MAX_SLOTS, THE_27
from .filters import GRAPHIC, curtis, eq_sections, equalize, limit, movement, plain
from . import color, jd, level, pitch

BANDS = ("bell", "low", "high", "lp", "hp", "notch")
_PARA = (60, 150, 400, 1000, 2500, 5000, 8000, 12000)
_num = lambda v, lo, hi: float(min(max(v, lo), hi))


def new_slot(key, on=True, mix=100.0, gain=0.0, **p): return dict(fx=key, on=on, mix=mix, gain=gain, p={q.key: p.get(q.key, q.default) for q in ALL[key].params})
def new_eq(mode="off", **k): return {**dict(mode=mode, on=True, post=False, trim=0.0, three=[0.0] * 3, graphic=[0.0] * 10, para=[dict(on=i in (0, 3, 6), type="bell", f=float(f), g=0.0, q=1.0) for i, f in enumerate(_PARA)]), **k}
def rack(*slots, eq=None, name="", rooted=0.0): return clean(dict(on=True, name=name, eq=eq or new_eq(), slots=list(slots), rooted=rooted))
def moved_to(d, old):
    """A rack copied onto a sound that had another one. What that sound's root already followed stays true."""
    k = (old or {}).get("rooted", 0.0); return {**copy.deepcopy(d), "rooted": k} if d else rack(rooted=k) if k else {}


def _value(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v): raise ValueError("Bad effect setting")
    return float(v)


def clean(d):
    """Check and complete settings from a file. Unknown effects and broken numbers are refused, out-of-range numbers are pulled in."""
    if not d: return {}
    try:
        e, E = d.get("eq") or {}, new_eq(); eq = dict(mode=e.get("mode", "off"), on=bool(e.get("on", True)), post=bool(e.get("post", False)), trim=_num(_value(e.get("trim", 0.0)), -24, 12))
        if eq["mode"] not in ("off", "three", "graphic", "para"): raise ValueError("Unknown equalizer type")
        for k, n in (("three", 3), ("graphic", 10)):
            v = [_num(_value(x), -18, 18) for x in e.get(k, E[k])]
            if len(v) != n: raise ValueError("Bad equalizer settings")
            eq[k] = v
        q = e.get("para", E["para"])
        if len(q) != 8 or any(b["type"] not in BANDS for b in q): raise ValueError("Bad equalizer settings")
        eq["para"] = [dict(on=bool(b["on"]), type=b["type"], f=_num(_value(b["f"]), 20, 20000), g=_num(_value(b["g"]), -18, 18), q=_num(_value(b["q"]), .1, 10)) for b in q]; S = []
        for s in d.get("slots", []):
            if s["fx"] not in ALL: raise ValueError(f"Unknown effect {s['fx']!r}")
            p = {}
            for c in ALL[s["fx"]].params:
                v = s.get("p", {}).get(c.key, c.default)
                if c.choices:
                    if v not in [x for x, _ in c.choices]: raise ValueError(f"Bad setting for {ALL[s['fx']].name}")
                    p[c.key] = v
                else: p[c.key] = _num(_value(v), c.lo, c.hi)
            S.append(dict(fx=s["fx"], on=bool(s.get("on", True)), mix=_num(_value(s.get("mix", 100)), 0, 100), gain=_num(_value(s.get("gain", 0)), -24, 12), p=p))
        rooted = _num(_value(d.get("rooted", 0.0)), -200, 200)      # semitones of pitch shift that the root already follows
        if len(S) > MAX_SLOTS: raise ValueError(f"A rack holds {MAX_SLOTS} effects")
    except (KeyError, TypeError, AttributeError) as x: raise ValueError(f"Bad effect settings: {x}") from None
    return dict(on=bool(d.get("on", True)), name=str(d.get("name", ""))[:60], eq=eq, slots=S, rooted=rooted)


def sounding(d):
    """Only what changes the audio, or {}."""
    if not d or not d["on"]: return {}
    eq = d["eq"] if d["eq"]["on"] and d["eq"]["mode"] != "off" else None; S = [s for s in d["slots"] if s["on"] and (s["mix"] or s["gain"])]
    return dict(eq=eq, slots=S) if eq or S else {}


def frames(d, n):
    """Length after the rack; only a tape-style pitch shift changes it."""
    for s in sounding(d).get("slots", []):
        if tape(s): n = pitch.length(s["p"], n)
    return n


def tape(s): return s["fx"] == "shifter" and s["p"]["length"] == "tape" and s["mix"] > 0
def moved(d):
    """Semitones by which the whole sound was shifted, so its root can follow."""
    return sum(s["p"]["semi"] + s["p"]["cents"] / 100 for s in sounding(d).get("slots", []) if s["fx"] == "shifter" and (s["mix"] >= 99.9 or tape(s)))


def offset(d): return moved(d) - (d or {}).get("rooted", 0.0)      # how far the edited audio sits from its root


def _motion(s):
    """The movement of one effect as filter settings, or None."""
    p = s["p"]
    if s["fx"] == "jdphase": return dict(mod="lfo", depth=jd.PHASE_OCT * p["depth"] / 100, rate=p["rate"], phase=0.0) if p["depth"] and p["pmix"] else None
    return p if p.get("mod", "off") != "off" and p["depth"] else None


def turns(d):
    """Does anything repeat (LFO or phaser)?"""
    return any((_motion(s) or {}).get("mod") == "lfo" for s in sounding(d).get("slots", []))


def fit_turns(d, seconds):
    """The same rack with every repeating movement making a whole number of turns in one loop, at the nearest possible speed."""
    d = copy.deepcopy(d)
    for s in d["slots"]:
        if (_motion(s) or {}).get("mod") == "lfo": hi = next(c.hi for c in ALL[s["fx"]].params if c.key == "rate"); s["p"]["rate"] = max(1, min(round(s["p"]["rate"] * seconds), int(hi * seconds))) / seconds
    return clean(d)


def drift(d, start, end, blend=0.0):
    """Octaves by which a moving cutoff fails to line up when the loop returns (all in seconds). The blend borrows sound from
    just before the loop start, so that part counts too."""
    out = 0.0; a = max(0.0, start - blend); u = np.linspace(a - start, 0, 40)
    for s in sounding(d).get("slots", []):
        p = _motion(s)
        if not p: continue
        m = movement(2 + int(end * 1000), 1000, p); v = lambda t: np.interp(t * 1000, np.arange(len(m)), m)
        out = max(out, float(np.abs(v(start + u) - v(end + u)).max()) if p["mod"] == "lfo" else float(np.ptp(v(np.linspace(a, end, 400)))))
    return out


def sweep_time(d):
    """Seconds until the last sweep has finished, 0 without one."""
    return max([(s["p"]["up_ms"] + s["p"]["down_ms"]) / 1000 for s in sounding(d).get("slots", []) if s["p"].get("mod") == "sweep" and s["p"]["depth"]], default=0.0)


def fit_sweeps(d, seconds):
    """The same rack with every sweep finished by the given time."""
    d = copy.deepcopy(d)
    for s in d["slots"]:
        p = s["p"]; t = p.get("up_ms", 0) + p.get("down_ms", 0)
        if p.get("mod") == "sweep" and t > seconds * 1000 > 2: k = seconds * 1000 / t; p["up_ms"] *= k; p["down_ms"] *= k
    return clean(d)


def run_slot(x, rate, s, seed=0):
    k, p, g = s["fx"], s["p"], ALL[s["fx"]].group; m = 1.0 if tape(s) else s["mix"] / 100; y = x
    if m:
        if g == "curtis": y = curtis(x, rate, k, p)
        elif g in ("filter", "clean"): y = plain(x, rate, k, p)
        elif g == "dynamics": y = level.dynamics(x, rate, k, p)
        elif g == "stereo": y = level.stereo(x, k, p)
        elif g == "pitch": y = pitch.pitch(x, rate, k, p)
        elif g == "jd": y = jd.run(x, rate, k, p)
        elif g == "analog": y = color.analog(x, rate, k, p)
        else: y = {"bit8": color.bits, "bit12": color.bits, "crusher": color.crusher, "reducer": color.reducer, "digsat": color.digsat}[k](x, rate, p, seed)
        if m < 1: y = x + m * (y - x)
    return y * 10 ** (s["gain"] / 20) if s["gain"] else y


def apply(x, rate, d):
    """(frames, channels) -> the same, through the rack. Returns x itself when nothing is active."""
    a = sounding(d)
    if not a or not len(x): return x
    y = np.asarray(x, float)
    if a["eq"] and not a["eq"]["post"]: y = equalize(y, rate, a["eq"])
    for i, s in enumerate(a["slots"]): y = run_slot(y, rate, s, zlib.crc32(f"{s['fx']}{i}".encode()))
    if a["eq"] and a["eq"]["post"]: y = equalize(y, rate, a["eq"])
    if not np.isfinite(y).all(): raise ValueError("An effect gave an unusable result. Lower its drive or resonance.")
    return y


def describe(d):
    a = sounding(d)
    return [] if not a else (["Equalizer"] if a["eq"] and not a["eq"]["post"] else []) + [ALL[s["fx"]].name for s in a["slots"]] + (["Equalizer"] if a["eq"] and a["eq"]["post"] else [])


def presets():
    S, r = new_slot, rack; L = [
        r(S("lowcut", freq=10), name="Clean studio"),
        r(S("cem3328", cutoff=5000, res=15), S("bit8", mix=80, clock=16000, dither="off"), name="Vintage 8-bit"),
        r(S("cem3372", gain=-2.0, cutoff=9000, res=20), S("bit12", clock=24000, dither="tpdf"), name="Warm 12-bit"),
        r(S("cem3320", cutoff=4500, res=35, sound="driven", drive=3), name="Analog brass"),
        r(S("cem3328", cutoff=7000, res=15), S("bit12", mix=25), name="Soft ensemble"),
        r(S("cem3350", mode="lp", cutoff=5000, q=1.0, mode2="bp", cutoff2=1500, q2=3.0, route="parallel", mod="lfo", rate=.2, depth=.5), name="Motion pad"),
        r(S("cem3396", cutoff=10000, res=12), S("bit12", mix=40), name="Warm keys"),
        r(S("cem3320", cutoff=6000, res=10), S("bit8", mix=50, clock=20000), name="Percussion grit"),
        r(S("jddist", type="2", drive=45), S("jdspec", b3=3.0, b4=4.0, b1=-3.0, width=2), name="Tube lead"),
        r(S("jddist", type="7", drive=60, mix=70), name="Fuzz"),
        r(S("jdspec", b1=9.0, b2=-6.0, b3=10.0, b4=-6.0, b5=9.0, width=5, gain=-6.0), name="Hollow voice"),
        r(S("jdphase", rate=.3, depth=50, res=35), name="Slow phase"),
        r(S("jdenh", sens=60, mix=45), name="Sparkle"),
        r(S("cem3372", gain=-5.0, cutoff=400, res=45, mod="sweep", depth=4, up_ms=2500), name="Opening sweep"),
        r(S("cem3372", gain=-5.0, cutoff=7000, res=45, mod="sweep", depth=-4, up_ms=2500), name="Closing sweep")]
    return {x["name"]: x for x in L}


# ---------------------------------------------------------------- measurements for the page
def response(slots, eq, rate, n=16384):
    """Real response, measured by sending a small click through the filters -> (freqs, dB). Movement is shown at its starting point."""
    x = np.zeros((n, 1)); x[0] = 1e-3; y = x
    if eq: y = equalize(y, rate, eq)
    for s in slots:
        s = copy.deepcopy(s)
        if "mod" in s["p"]: s["p"]["mod"] = "off"
        if "fm" in s["p"]: s["p"]["fm"] = 0
        if s["fx"] == "jdphase": s["p"]["depth"] = 0.0
        y = run_slot(y, rate, s)
    return np.fft.rfftfreq(n, 1 / rate), 20 * np.log10(np.abs(np.fft.rfft(y[:, 0])) / 1e-3 + 1e-9)
