"""Pitch: fixed copies and shifts. Phase vocoder with locked peaks; attacks restart the phases so hits stay sharp."""
from __future__ import annotations
import numpy as np
from scipy import signal


def warp(x, m):
    """Resample to exactly m frames, with padding so the ends do not wrap into each other."""
    n = len(x); pad = min(4096, n); k = max(1, int(round(pad * m / n))); z = np.zeros((pad, x.shape[1]))
    return signal.resample(np.concatenate([z, x, z]), m + 2 * k, axis=0)[k:k + m]


def _stretch(x, ratio, N):
    """Same pitch, `ratio` times as long."""
    H = N // 4; w = np.hanning(N + 1)[:-1]; n = len(x); m = int(np.ceil(n * ratio)); K = m // H + 5; pad = np.concatenate([np.zeros(2 * N), x, np.zeros(2 * N + 4 * H)])
    out, sm = np.zeros(m + 2 * N + 6 * H), np.zeros(m + 2 * N + 6 * H); prev = None; e0 = 0.0
    for k in range(K):
        c = k * H; t = 2 * N + int(round((c - N // 2) / ratio)) - N // 2      # analysis frame centred where this output frame lands
        if t + N > len(pad): break
        t = max(H, t); X = np.fft.rfft(pad[t:t + N] * w); B = np.fft.rfft(pad[t - H:t - H + N] * w); mag = np.abs(X); e = float((mag ** 2).sum()); b = float((np.abs(B) ** 2).sum())
        if prev is None or e > 6 * b + 1e-9 and e > 3 * e0: Y = X                                       # an attack: take the recorded phases
        else:
            pk = np.flatnonzero((mag[2:-2] > mag[1:-3]) & (mag[2:-2] >= mag[3:-1]) & (mag[2:-2] > mag[:-4]) & (mag[2:-2] >= mag[4:])) + 2
            if len(pk):
                rot = prev[pk] * X[pk] * np.conj(B[pk]); rot = rot / np.maximum(np.abs(rot), 1e-20) * np.conj(X[pk]) / np.maximum(mag[pk], 1e-20)
                edge = (pk[1:] + pk[:-1]) // 2 + 1; Y = X * np.repeat(rot, np.diff(np.r_[0, edge, len(X)]))
            else: Y = X
        prev = Y / np.maximum(np.abs(Y), 1e-20); e0 = e; out[c:c + N] += np.fft.irfft(Y) * w; sm[c:c + N] += w * w
    out /= np.maximum(sm, .1); return out[N // 2 + N // 2:][:m]


def shift(x, rate, semitones, hits=False):
    """Change pitch, keep length. Hits use short windows, which keep the strike sharp but cannot hold a clear low note."""
    if not semitones: return x
    r = 2 ** (semitones / 12); N = 4096 if rate >= 32000 else 2048 if rate >= 16000 else 1024; N = N // 8 if hits else N; return np.stack([warp(_stretch(x[:, c], r, N)[:, None], len(x))[:, 0] for c in range(x.shape[1])], 1)


def length(p, n):
    """Frames after a tape-style shift."""
    return max(2, int(round(n / 2 ** ((p["semi"] + p["cents"] / 100) / 12))))


def pitch(x, rate, key, p):
    g = lambda db: 0.0 if db <= -48 else 10 ** (db / 20); hits = p["material"] == "hits"
    if key == "shifter":
        s = p["semi"] + p["cents"] / 100
        return x if not s else warp(x, length(p, len(x))) if p["length"] == "tape" else shift(x, rate, s, hits)
    if key == "detune": v = {"both": (1, -1), "up": (1,), "down": (-1,)}[p["voices"]]; V = [(d * p["cents"] / 100, g(p["level"])) for d in v]; off = 0
    elif key == "octave": V = [(-12, g(p["down"])), (12, g(p["up"]))]; off = 0
    else: V = [(p["semi1"], g(p["level1"])), (p["semi2"], g(p["level2"]))]; off = int(p["offset"] / 1000 * rate)
    y = x
    for s, a in V:
        if not a: continue
        v = shift(x, rate, s, hits); y = y + a * (np.concatenate([np.zeros((off, x.shape[1])), v])[:len(x)] if off else v)
    pk = np.abs(y).max(initial=0); top = max(np.abs(x).max(initial=0), 1e-9); return y * (top / pk) if pk > top else y
