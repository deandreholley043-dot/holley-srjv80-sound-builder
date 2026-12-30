"""Dynamics and stereo."""
from __future__ import annotations
import math
import numpy as np
from scipy import ndimage

gain = lambda db: 10 ** (db / 20)
_co = lambda ms, rate: math.exp(-1 / max(1e-9, ms / 1000 * rate))
def _db(x): return 20 * np.log10(np.maximum(np.abs(x).max(axis=1), 1e-7))       # channels linked


def _follow(target, down, up):
    """One-pole smoothing with separate speeds for falling and rising."""
    y = 0.0; out = [0.0] * len(target)
    for n, t in enumerate(target.tolist()): k = down if t < y else up; y = t + (y - t) * k; out[n] = y
    return np.array(out)


def static(key, p, L):
    """Gain in dB for a steady level L in dB."""
    T, r, W = p["threshold"], p["ratio"], max(p["knee"], 1e-6)
    if key == "compressor": o = L - T; s = 1 / r - 1; return np.where(o <= -W / 2, 0, np.where(o >= W / 2, s * o, s * (o + W / 2) ** 2 / (2 * W)))
    o = T - L; s = 1 - r; return np.maximum(np.where(o <= -W / 2, 0, np.where(o >= W / 2, s * o, s * (o + W / 2) ** 2 / (2 * W))), -p["range"])


def dynamics(x, rate, key, p):
    if not len(x): return x
    if key == "compressor": g = _follow(static(key, p, _db(x)), _co(p["attack"], rate), _co(p["release"], rate)); return x * gain(g)[:, None]
    if key == "expander":
        # hold the level over one low bass cycle, so the gain does not chase the waveform itself
        g = _follow(static(key, p, _held(x, rate)), _co(p["release"], rate), _co(p["attack"], rate)); return x * gain(g)[:, None]
    if key == "gate": return x * gain(_gate(_held(x, rate), rate, p))[:, None]
    if key == "limiter": return _limit(x * gain(p["push"]), rate, p)
    L = np.maximum(_held(x, rate, 12), -70); f, s = _lag(L, _co(1, rate), _co(60, rate)), _lag(L, _co(35, rate), _co(60, rate)); hit = np.clip((f - s) / 12, 0, 1)
    f2, s2 = _lag(L, _co(1, rate), _co(20, rate)), _lag(L, _co(1, rate), _co(400, rate)); tail = np.clip((s2 - f2) / 6, 0, 1); return x * gain(p["attack"] * hit + p["sustain"] * tail)[:, None]


def _held(x, rate, ms=25): n = max(1, int(rate * ms / 1000)); return ndimage.maximum_filter1d(_db(x), n, origin=(n - 1) // 2)       # looks back only


def _lag(L, up, down):
    y = -70.0; out = [0.0] * len(L)
    for n, t in enumerate(L.tolist()): y = t + (y - t) * (up if t > y else down); out[n] = y
    return np.array(out)


def _gate(L, rate, p):
    T, H, lo = p["threshold"], int(p["hold"] / 1000 * rate), p["range"]; up, dn = _co(p["attack"], rate), _co(p["release"], rate); y = lo; left = 0; is_open = False; out = [0.0] * len(L)
    for n, v in enumerate(L.tolist()):
        if v >= T or is_open and v >= T - 4: is_open = True; left = H        # closes 4 dB lower than it opens, so it does not chatter
        elif left > 0: left -= 1
        else: is_open = False
        t = 0.0 if is_open else lo; y = t + (y - t) * (up if t > y else dn); out[n] = y
    return np.array(out)


def _limit(x, rate, p):
    from ..recipe import resample
    c = gain(p["ceiling"]); u = np.abs(resample(x, rate, rate * 4)[:len(x) * 4]).max(axis=1).reshape(len(x), 4).max(axis=1); pk = np.maximum(np.maximum(u, np.abs(x).max(axis=1)), 1e-9)
    need = np.minimum(1.0, c / pk)
    if need.min() >= 1: return x
    n = max(1, int(p["attack"] / 1000 * rate)) | 1; g = ndimage.minimum_filter1d(need, n); k = _co(p["release"], rate); y = 1.0; out = [0.0] * len(g)
    for i, t in enumerate(g.tolist()): y = t if t < y else t + (y - t) * k; out[i] = y
    g = np.minimum(ndimage.uniform_filter1d(np.array(out), n, mode="nearest"), need); return x * g[:, None]      # the average of a window minimum never exceeds what any frame needs


def stereo(x, key, p):
    if x.shape[1] != 2: return x
    M, S = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2; m, s = (gain(p["mid"]), gain(p["side"])) if key == "midside" else (1.0, p["width"] / 100)
    return np.stack([m * M + s * S, m * M - s * S], 1)
