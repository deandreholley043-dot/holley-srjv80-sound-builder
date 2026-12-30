"""Vintage digital and analog color."""
from __future__ import annotations
import math
import numpy as np
from scipy import signal
from .filters import biquad, onepole

gain = lambda db: 10 ** (db / 20)
OS = 4


# ---------------------------------------------------------------- digital
def quantize(x, bits, dither="off", seed=0):
    """Signed steps with saturation at both ends, never wrap-around. The dither is the same every time for the same seed."""
    S = 2 ** (int(bits) - 1); d = 0.0
    if dither != "off": r = np.random.Generator(np.random.PCG64(seed)); d = r.random(x.shape) - .5 if dither == "rpdf" else r.random(x.shape) - r.random(x.shape)
    return np.clip(np.floor(S * x + d + .5), -S, S - 1) / S


def _fit(y, n): return y[:n] if len(y) >= n else np.pad(y, ((0, n - len(y)), (0, 0)))


def clocked(x, rate, clock, alias, inner):
    """Run `inner` at another sample clock. Clean is band-limited both ways."""
    from ..recipe import resample
    clock = int(round(clock / 50) * 50)
    if not clock or clock >= rate: return inner(x)
    n = len(x)
    if alias == "clean": return _fit(resample(inner(resample(x, rate, clock)), clock, rate), n)
    src = _fit(resample(resample(x, rate, clock), clock, rate), n) if alias == "hold" else x
    i = np.floor(np.arange(n) * clock / rate + 1e-9); first = np.minimum(np.ceil(np.unique(i) * rate / clock - 1e-9).astype(int), n - 1)
    return inner(src[first])[i.astype(int)]


def bits(x, rate, p, seed):
    y = x * gain(p["drive"]) if p["drive"] else x
    if p["clip"] == "on": y = np.tanh(y)
    y = clocked(y, rate, p["clock"], p["alias"], lambda v: quantize(v, p["bits"], p["dither"], seed))
    if p["drive"]: y = y / gain(p["drive"])
    if p["post"] >= 500: y = onepole(y, p["post"], rate) if p["poles"] == "1" else signal.sosfilt(biquad("lp", p["post"], rate)[None], y, axis=0)
    return y


def crusher(x, rate, p, seed): g = gain(p["drive"]); return clocked(x * g, rate, p["clock"], "creative", lambda v: quantize(v, p["bits"])) / g
def reducer(x, rate, p, seed): return x if p["factor"] <= 1 else clocked(x, rate, max(500, rate / p["factor"]), p["alias"], lambda v: v)


def digsat(x, rate, p, seed):
    y = np.clip(x * gain(p["drive"]), -1, 1); return _match(quantize(y, p["bits"]), x)


# ---------------------------------------------------------------- analog
def _match(y, x):
    """Keep the peak where it was, so more drive means denser, not louder or clipped."""
    a, b = np.abs(x).max(initial=0), np.abs(y).max(initial=0); return y * (a / b) if a > 0 and b > 0 else y


def curve(key, p):
    """The static bend of each color, as a function."""
    if key == "tape": b = p["bias"] / 100 * .5; f = lambda v: v / np.sqrt(1 + v * v); return lambda v: f(v + b) - f(b)
    if key == "tube": b = p["bias"] / 100 * .8; return lambda v: np.where(v + b > 0, np.tanh(v + b), np.tanh((v + b) * .8) / .8) - math.tanh(b)
    if key == "softclip":
        t = gain(p["threshold"]); return lambda v: np.where(np.abs(v) <= t, v, np.sign(v) * (t + max(1 - t, 1e-6) * np.tanh((np.abs(v) - t) / max(1 - t, 1e-6))))
    if key == "warmth": k = p["amount"] / 100; return lambda v: v + k * (.12 * v * v - .10 * v ** 3)
    b = p["bias"] / 100 * .6; f = lambda v: np.tanh(1.5 * v + .5 * v * np.abs(v) / (1 + np.abs(v))); return lambda v: f(v + b) - f(np.array(b))


def bend(x, rate, fn, OS=OS, keep=True):
    """Bend at several times the rate. Only the added harmonics pass the resampler, so the original highs are untouched; any DC shift is removed."""
    from ..recipe import resample
    u = resample(x, rate, rate * OS); e = 1e-5; slope = float((fn(np.array(e)) - fn(np.array(-e))) / (2 * e)) if keep else 0.0      # keep is for mild bends; at high gain the two large parts would not cancel cleanly
    return slope * x + onepole(resample(fn(u) - slope * u, rate * OS, rate)[:len(x)], 8, rate, True)


def analog(x, rate, key, p):
    if key == "warmth":
        k = p["amount"] / 100; y = bend(x, rate, curve(key, p)); return signal.sosfilt(np.array([biquad("low", 150, rate, db=2.5 * k), biquad("high", 9000, rate, db=-3 * k)]), y, axis=0)
    y = x * gain(p["drive"])
    if key == "overdrive": y = y - .7 * onepole(y, 180, rate)            # keep the bass from turning to mud
    y = bend(y, rate, curve(key, p))
    if p["tone"] < 19999: y = onepole(y, p["tone"], rate)
    return _match(y, x)
