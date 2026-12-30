"""Equalizer, plain filters and the five Curtis-derived filters.

Clean sound: the exact discrete transfer function, run by SciPy. Moving cutoff or Driven sound: the same trapezoidal
(zero-delay) circuit solved sample by sample. Both give the same result when they should; a test compares them.
"""
from __future__ import annotations
import math
from functools import lru_cache
import numpy as np
from scipy import signal

GRAPHIC = (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


def limit(rate): return min(20000.0, .45 * rate)


# ---------------------------------------------------------------- plain filters
def biquad(kind, f, rate, q=.7071, db=0.0):
    """RBJ cookbook section."""
    w = 2 * math.pi * min(f, limit(rate)) / rate; c, s = math.cos(w), math.sin(w); al = s / (2 * q); A = 10 ** (db / 40)
    if kind == "bell": b, a = (1 + al * A, -2 * c, 1 - al * A), (1 + al / A, -2 * c, 1 - al / A)
    elif kind == "low": k = 2 * math.sqrt(A) * al; b = (A * (A + 1 - (A - 1) * c + k), 2 * A * (A - 1 - (A + 1) * c), A * (A + 1 - (A - 1) * c - k)); a = (A + 1 + (A - 1) * c + k, -2 * (A - 1 + (A + 1) * c), A + 1 + (A - 1) * c - k)
    elif kind == "high": k = 2 * math.sqrt(A) * al; b = (A * (A + 1 + (A - 1) * c + k), -2 * A * (A - 1 + (A + 1) * c), A * (A + 1 + (A - 1) * c - k)); a = (A + 1 - (A - 1) * c + k, 2 * (A - 1 - (A + 1) * c), A + 1 - (A - 1) * c - k)
    elif kind == "lp": b, a = ((1 - c) / 2, 1 - c, (1 - c) / 2), (1 + al, -2 * c, 1 - al)
    elif kind == "hp": b, a = ((1 + c) / 2, -(1 + c), (1 + c) / 2), (1 + al, -2 * c, 1 - al)
    elif kind == "bp": b, a = (al, 0, -al), (1 + al, -2 * c, 1 - al)
    elif kind == "notch": b, a = (1, -2 * c, 1), (1 + al, -2 * c, 1 - al)
    else: raise ValueError(kind)
    return np.array([*b, *a], float) / a[0]


def steep(kind, f, rate, q, order):
    """Butterworth cascade; Q above or below 0.71 raises or lowers the corner."""
    qs = [1 / (2 * math.cos(math.pi * (2 * i + 1) / (2 * order))) for i in range(order // 2)]; qs[-1] *= q / .7071
    return np.array([biquad(kind, f, rate, k) for k in qs])


def onepole(x, f, rate, high=False):
    g = math.tan(math.pi * min(f, .49 * rate) / rate); a = g / (1 + g); b = [a, a] if not high else [1 / (1 + g), -1 / (1 + g)]
    return signal.lfilter(b, [1, (g - 1) / (g + 1)], x, axis=0)


def plain(x, rate, key, p):
    if key == "lowcut": sos = biquad("hp", p["freq"], rate)[None]
    elif key in ("lowpass", "highpass"): sos = steep(key[:1] + "p", p["freq"], rate, p["q"], int(p["slope"]) // 6)
    elif key == "resonant": sos = steep("lp", p["freq"], rate, p["q"], int(p["slope"]) // 6)
    else: sos = biquad({"bandpass": "bp", "notch": "notch"}[key], p["freq"], rate, p["q"])[None]
    return signal.sosfilt(sos, x, axis=0)


# ---------------------------------------------------------------- equalizer
def eq_sections(eq, rate):
    """Only bands that do something and that this sample rate can carry."""
    top = limit(rate); m = eq["mode"]
    if m == "three": b = [("low", 200, .7071, eq["three"][0]), ("bell", 1000, .6, eq["three"][1]), ("high", 5000, .7071, eq["three"][2])]
    elif m == "graphic": b = [("bell", f, 1.41, g) for f, g in zip(GRAPHIC, eq["graphic"])]
    elif m == "para": b = [(q["type"], q["f"], q["q"], q["g"]) for q in eq["para"] if q["on"]]
    else: b = []
    return [biquad(k, f, rate, q, g) for k, f, q, g in b if f <= top and (g or k in ("lp", "hp", "notch"))]


def equalize(x, rate, eq):
    s = eq_sections(eq, rate)
    if s: x = signal.sosfilt(np.array(s), x, axis=0)
    return x * 10 ** (eq["trim"] / 20) if eq["trim"] else x


# ---------------------------------------------------------------- Curtis-derived four-pole
SELF = 1.08                        # feedback, relative to the start of oscillation, allowed in the experimental mode
COMP = dict(cem3320=0.0, cem3328=None, cem3372=.9, cem3396=.375)      # share of the resonance feedback also taken from the input


def feedback(key, res, osc):
    """Resonance knob -> loop gain, 1 = starts to oscillate. The clean sound always stays below that."""
    r = res / 100; r = r ** .85 if key in ("cem3320", "cem3328") else r; return r * (SELF if osc else .98)


@lru_cache(maxsize=512)
def corner(r):
    """-3 dB point of the resonant four-pole low-pass, relative to its pole frequency, measured from its own low end."""
    k = 4 * r; c = 2 * (1 + k) ** 2                       # |(1+jw)^4 + k|^2 = 2 (1+k)^2, solved for W = w^2
    p = np.polyadd(np.polymul([1, -6, 1 + k], [1, -6, 1 + k]), np.polymul([16, 0], [1, -2, 1])); p[-1] -= c
    w = np.roots(p); return math.sqrt(max(v.real for v in w if abs(v.imag) < 1e-6 * max(1, abs(v)) and v.real > 0))


def pole_gain(mode, r, fc, rate):
    """Trapezoidal integrator gain that puts the displayed cutoff where it is shown."""
    t = np.tan(np.pi * np.clip(fc, 5, .47 * rate) / rate); return t / corner(round(r, 6)) if mode == "lp" else t * corner(round(r, 6)) if mode == "hp" else t


def _four_sos(mode, r, a, g):
    """Closed-form poles of the four-stage loop, carried to discrete time by the same trapezoidal rule."""
    w = (4 * r) ** .25 * np.exp(1j * np.pi / 4 * np.array([1, 3, 5, 7])); G = 1 + a * 4 * r
    if mode == "lp": z, p, k = [], -1 + w, 1.0
    elif mode == "hp": z, p, k = [0] * 4, 1 / (-1 + w), 1 / (1 + 4 * r)
    elif mode == "bp": q = math.sqrt(r); z, p, k = [0] * 2, np.concatenate([np.roots([1, 2 - 2 * q, 1]), np.roots([1, 2 + 2 * q, 1])]), 4.0
    else: v = r ** .25 * np.exp(1j * np.pi / 4 * np.array([1, 3, 5, 7])); z, p, k = [1] * 4, (v - 1) / (v + 1), 1 / (1 + r)
    p = np.array(p, complex); z = np.array(z, complex); k = k * G * g ** (len(p) - len(z)); return signal.zpk2sos(*signal.bilinear_zpk(z * g, p * g, k, .5))


def _shape_in(key, x, d):
    """What the input stage does before the loop. The 3320 type stays linear almost up to clipping, with a trace of second harmonic."""
    if key != "cem3320": return x
    v = x * d; v = v + .004 * v * v; return v / (1 + np.abs(v / 1.15) ** 10) ** .1 / d


def _four_loop(x, g, mode, r, a, sat, fb_only):
    """Four zero-delay stages round one feedback loop. sat 0 = linear. fb_only bends the feedback alone (3320 type);
    otherwise the sum of input and feedback is bent. The one unknown has a single root and Newton approaches it from one side."""
    tanh = math.tanh; K = {"lp": 4 * r, "hp": 4 * r, "bp": -4 * r, "ap": r}[mode]; types = {"lp": "llll", "hp": "hhhh", "bp": "hhll", "ap": "aaaa"}[mode]
    G = (1 + a * abs(K)) * (4 if mode == "bp" else 1); s1 = s2 = s3 = s4 = 0.0; out = [0.0] * len(x); fixed = np.ndim(g) == 0
    def co(t, h): return (h, 1 - h) if t == "l" else (1 - h, h - 1) if t == "h" else (2 * h - 1, 2 * (1 - h))
    h_all = [float(g / (1 + g))] * len(x) if fixed else (g / (1 + g)).tolist(); last = -1.0; t1, t2, t3, t4 = types
    for n, (v, h) in enumerate(zip(x.tolist(), h_all)):
        if h != last: last = h; (a1, b1), (a2, b2), (a3, b3), (a4, b4) = co(t1, h), co(t2, h), co(t3, h), co(t4, h); c4 = a4; c3 = a4 * a3; c2 = c3 * a2; Q = K * c2 * a1; D = 1 / (1 + Q)
        S = c2 * b1 * s1 + c3 * b2 * s2 + c4 * b3 * s3 + b4 * s4
        if not sat: u = (v * G - K * S) * D
        elif fb_only:                                    # y + Q*bend(y) = P*v + S
            R = v * G * (Q / K if K else 0.0) + S; y = R * D
            if K and abs(y * sat) > 1e-4:
                y = y if Q > 0 else R
                for _ in range(30):
                    t = tanh(sat * y); e = (y + Q * t / sat - R) / (1 + Q * (1 - t * t)); y -= e
                    if -1e-9 < e < 1e-9: break
            u = v * G - K * tanh(sat * y) / sat
        else:                                            # u + Q*bend(u) = v - K*S
            R = v * G - K * S; u = R * D
            if abs(u * sat) > 1e-4:
                u = u if Q > 0 else R
                for _ in range(30):
                    t = tanh(sat * u); e = (u + Q * t / sat - R) / (1 + Q * (1 - t * t)); u -= e
                    if -1e-9 < e < 1e-9: break
            u = tanh(sat * u) / sat
        # low-pass part of each stage, then its state; the stage output follows from its type
        l = h * u + (1 - h) * s1; s1 = 2 * l - s1; y = l if t1 == "l" else u - l if t1 == "h" else 2 * l - u; u = y
        l = h * u + (1 - h) * s2; s2 = 2 * l - s2; y = l if t2 == "l" else u - l if t2 == "h" else 2 * l - u; u = y
        l = h * u + (1 - h) * s3; s3 = 2 * l - s3; y = l if t3 == "l" else u - l if t3 == "h" else 2 * l - u; u = y
        l = h * u + (1 - h) * s4; s4 = 2 * l - s4; out[n] = l if t4 == "l" else u - l if t4 == "h" else 2 * l - u
    return np.array(out)


def movement(n, rate, p):
    """Cutoff offset in octaves for every frame, or None. Starts at the same phase every time."""
    if p["mod"] == "off" or not p["depth"]: return None
    t = np.arange(n) / rate
    if p["mod"] == "lfo": return p["depth"] * np.sin(2 * np.pi * (p["rate"] * t + p["phase"] / 360))
    u = p["up_ms"] / 1000; c = np.clip(t / u, 0, 1); c = c * c * (3 - 2 * c)
    if p["down_ms"]: d = np.clip((t - u) / (p["down_ms"] / 1000), 0, 1); c = c * (1 - d * d * (3 - 2 * d))
    return p["depth"] * c


SAT = dict(cem3320=.7, cem3328=.5, cem3372=.69, cem3396=.69, cem3350=.6)     # .69: 1% distortion for a sine at -6 dBFS


def curtis(x, rate, key, p):
    from ..recipe import resample
    hot = p["sound"] == "driven"; os = int(p["os"]) if hot else 1; R = rate * os; n = len(x); y = resample(x, rate, R)[:n * os] if os > 1 else x
    top = min(.45 * rate, 20000.0); fc = min(p["cutoff"], top); mv = movement(len(y), R, p); d = 10 ** (p["drive"] / 20) if hot else 1.0
    if key == "cem3350": z = _dual(y, R, p, top, mv, d if hot else 0)
    else:
        mode = p.get("mode", "lp"); osc = hot and p["osc"] == "on"; r = feedback(key, p["res"], osc); a = COMP[key] if COMP[key] is not None else p["comp"] / 100
        fm = p.get("fm", 0) / 100
        if mv is None and not hot and not fm: z = signal.sosfilt(_four_sos(mode, r, a, float(pole_gain(mode, r, fc, R))), y, axis=0)
        else:
            sat = SAT[key] * d if hot else 0.0; cols = []
            for c in range(y.shape[1]):
                o = (mv if mv is not None else 0.0) + (4 * fm * np.clip(y[:, c], -1, 1) if fm else 0.0); f = np.clip(fc * 2.0 ** o, 20, top) if np.ndim(o) else fc
                cols.append(_four_loop(_shape_in(key, y[:, c], d) if hot else y[:, c], pole_gain(mode, r, f, R), mode, r, a, sat, key == "cem3320"))
            z = np.stack(cols, 1)
    z = resample(z, R, rate)[:n] if os > 1 else z
    if not np.isfinite(z).all(): raise ValueError("The filter became unstable. Lower the resonance or the drive.")
    return z


# ---------------------------------------------------------------- two separate two-pole filters
def _svf_sos(mode, g, q):
    k = 1 / q; d = np.array([1 + g * (g + k), 2 * g * g - 2, 1 + g * (g - k)]); b = {"lp": [g * g, 2 * g * g, g * g], "hp": [1, -2, 1], "bp": [g * k, 0, -g * k]}[mode]; return np.array([*b, *d])[None] / d[0]


def _svf_loop(x, g, mode, q):
    k = 1 / q; s1 = s2 = 0.0; out = [0.0] * len(x)
    for n, (v, h) in enumerate(zip(x.tolist(), g.tolist())):
        c = 1 / (1 + h * (h + k)); v1 = c * (s1 + h * (v - s2)); v2 = s2 + h * v1; s1 = 2 * v1 - s1; s2 = 2 * v2 - s2; out[n] = v2 if mode == "lp" else k * v1 if mode == "bp" else v - k * v1 - v2
    return np.array(out)


def _dual(x, rate, p, top, mv, drive):
    if drive: s = SAT["cem3350"] * drive; x = np.tanh(s * x) / s
    def one(y, mode, f, q):
        lim = min(top, .47 * rate); hold = 1 / max(1.0, q) if p["level"] == "peak" and mode != "bp" else q if p["level"] == "pass" and mode == "bp" else 1.0
        if mv is None: y = signal.sosfilt(_svf_sos(mode, math.tan(math.pi * min(f, lim) / rate), q), y, axis=0)
        else: g = np.tan(np.pi * np.clip(f * 2.0 ** mv, 20, lim) / rate); y = np.stack([_svf_loop(y[:, c], g, mode, q) for c in range(y.shape[1])], 1)
        return y * hold
    a = one(x, p["mode"], p["cutoff"], p["q"])
    if p["mode2"] == "off": return a
    return one(a, p["mode2"], p["cutoff2"], p["q2"]) if p["route"] == "serial" else (a + one(x, p["mode2"], p["cutoff2"], p["q2"])) / 2
