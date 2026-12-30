"""Distortion, Phaser, Spectrum and Enhancer after the JD-800 and JD-990.

Published by Roland: the seven names and their one-line characters, Drive and Level 0-100, six bands at 250 Hz to 8 kHz with
+/-15 dB and a shared width of 1-5, Sens and Mix 0-100, and for the phaser Manual 50 Hz-15 kHz, Rate 0.1-10 Hz, Depth,
Resonance and Mix 0-100. Not published: the curves and filters. Those are ours, chosen to fit the
descriptions, with distortion rising from step 1 to step 7.
"""
from __future__ import annotations
import numpy as np
from scipy import signal
from .color import _match, bend, gain
from .filters import _four_loop, biquad, limit

BANDS = (250, 500, 1000, 2000, 4000, 8000)
WIDTH = (.7, 1.1, 1.8, 3.2, 6.0)                      # Q for width 1 to 5
#      gain range dB, hardness, asymmetry, filters before, filters after: (kind, Hz, Q, dB)
STEP = {"1": (0, 24, 2, .10, (), (("lp", 3500, .6, 0),)),
        "2": (3, 30, 2.4, .25, (("low", 150, .7, -4),), (("lp", 7000, .7, 0),)),
        "3": (5, 34, 2.6, .15, (("bell", 2500, .8, 9),), (("high", 3000, .7, 5),)),
        "4": (7, 39, 3.5, .08, (("low", 120, .7, -4),), (("lp", 4000, .7, 0), ("bell", 130, .9, 4))),
        "5": (9, 44, 4, .05, (("low", 300, .7, -9),), (("high", 2500, .7, 7),)),
        "6": (12, 50, 5, .05, (), (("low", 160, .7, 5), ("bell", 700, .8, -4), ("high", 3500, .7, 4))),
        "7": (16, 64, 9, .12, (), (("low", 160, .7, 5), ("bell", 700, .8, -4), ("high", 3500, .7, 4)))}


def curve(p):
    lo, hi, n, b, *_ = STEP[p["type"]]; g = gain(lo + (hi - lo) * p["drive"] / 100); f = lambda v: v / (1 + np.abs(v) ** n) ** (1 / n); return lambda v: f(g * np.asarray(v, float) + b) - f(np.array(b))


def _chain(x, rate, L): return signal.sosfilt(np.array([biquad(k, f, rate, q, d) for k, f, q, d in L]), x, axis=0) if L else x


PHASE_OCT = 3.0                                        # octaves each way at depth 100


def phaser(x, rate, p):
    """Four moving all-pass stages. Notches lie at 0.41 and 2.41 times the moving frequency. Resonance feeds the shifted sound back and
    is scaled so the peaks stay at the level of the original."""
    m = p["pmix"] / 100; r = .9 * p["res"] / 100 * m
    if not m: return x
    f = p["manual"] * 2.0 ** (PHASE_OCT * p["depth"] / 100 * np.sin(2 * np.pi * p["rate"] * np.arange(len(x)) / rate)); g = np.tan(np.pi * np.clip(f, 20, .45 * rate) / rate)
    w = np.stack([_four_loop(x[:, c], g, "ap", -r, 0.0, 0.0, False) for c in range(x.shape[1])], 1); return (x + r * w + m * w) * (1 - r) / (1 + m)


def run(x, rate, key, p):
    if key == "jdphase": return phaser(x, rate, p)
    if key == "jdspec":
        L = [("bell", f, WIDTH[int(round(p["width"])) - 1], p[f"b{i}"]) for i, f in enumerate(BANDS, 1) if p[f"b{i}"] and f <= limit(rate)]; return _chain(x, rate, L)
    if key == "jddist":
        *_, pre, post = STEP[p["type"]]; y = _chain(bend(_chain(x, rate, pre), rate, curve(p), 8, False), rate, post); return _match(y, x) * (p["level"] / 100)
    if not p["sens"] or not p["mix"]: return x
    s = p["sens"] / 100; b = signal.sosfilt(biquad("hp", 700, rate)[None], x, axis=0); top = np.abs(b).max(initial=0)
    if top < 1e-7: return x
    f = lambda v: np.tanh(v + .4) - np.tanh(.4); h = signal.sosfilt(biquad("hp", 2500, rate)[None], bend(b / top * gain(30 * s), rate, f), axis=0)
    y = x + h * top * np.sqrt(s) * p["mix"] / 100; return _match(y, x) if np.abs(y).max() > np.abs(x).max() else y
