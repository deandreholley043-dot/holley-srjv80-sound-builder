"""Loops for struck and plucked strings.

A piano note never holds still: it decays, its overtones are slightly out of tune, and its strings beat. No stretch of it
repeats cleanly. So the strike and early decay stay as recorded, then the sound is blended into a steady tone built from
that note's own overtones, measured at the blend and each moved to the nearest frequency that fits the loop a whole number
of times. The loop repeats exactly; the fade-out is left to an envelope (the synth's, or the app's while auditioning).
"""
from __future__ import annotations
import numpy as np
from scipy import signal

MAX_PARTIALS = 120


def _peaks(seg, rate, f0):
    """Strongest overtones of a mono segment -> frequencies in Hz."""
    n = len(seg); nf = 1 << int(np.ceil(np.log2(n * 4))); s = np.abs(np.fft.rfft(seg * np.hanning(n), nf)); hz = rate / nf
    i, _ = signal.find_peaks(s, height=s.max() * 10 ** (-70 / 20), distance=max(1, int(.55 * f0 / hz))); i = i[(i * hz > .6 * f0) & (i * hz < .46 * rate) & (i > 0) & (i < len(s) - 1)]
    i = i[np.argsort(-s[i])[:MAX_PARTIALS]]; a, b, c = (np.log(s[i + k] + 1e-12) for k in (-1, 0, 1)); return (i + .5 * (a - c) / (a - 2 * b + c + 1e-12)) * hz, s[i]


def _window(rate, f0): return int(max(.12, 7 / f0) * rate) | 1


def _amps(y, c, w, f, rate):
    """Complex level of each frequency around frame c -> (partials, channels)"""
    a, b = max(0, c - w // 2), min(len(y), c + w // 2 + 1); h = np.hanning(b - a + 2)[1:-1]; t = (np.arange(a, b) - c) / rate
    return 2 * (np.exp(-2j * np.pi * np.outer(f, t)) * h) @ y[a:b] / h.sum()


def pitch_at(y, c, rate):
    from .analysis import pitch
    w = int(.6 * rate); return pitch(y[max(0, c - w // 2):c + w // 2], rate)["f0"]


def render_tail(y, rate, ls, le, blend, f0):
    """Recording before the loop, matched steady tone from the loop start on."""
    L = le - ls; blend = int(min(blend, ls - 2)); g = blend // 3; m = blend - g
    if m < 16 or not f0 or L < 8 * rate / f0 or le > len(y): return y
    c = ls - g - m // 2; w = _window(rate, f0); k = min(len(y), c + w); seg = y[max(0, c - w):k].mean(axis=1)
    if np.abs(seg).max() < 1e-6: seg = y[max(0, c - w):k, 0]
    f, _ = _peaks(seg, rate, f0)
    if not len(f): return y
    A = _amps(y, c, w, f, rate); q = np.round(f * L / rate); keep = q > 0; f, A, q = f[keep], A[keep], q[keep]; t = np.arange(ls - blend, le) - c; out = np.zeros((len(t), y.shape[1]))
    for n in range(0, len(f), 24): out += (np.exp(2j * np.pi * np.outer(t, q[n:n + 24]) / L) @ A[n:n + 24]).real
    r = .5 - .5 * np.cos(np.linspace(0, np.pi, m + 2)[1:-1]); z = y.copy(); z[ls - blend:le] = out; z[ls - blend:ls - g] = y[ls - blend:ls - g] * (1 - r)[:, None] + out[:m] * r[:, None]
    n = min(len(y) - le, int(.05 * rate))         # what follows is only used by players that ignore the loop
    if n > 1: v = np.linspace(0, 1, n)[:, None]; z[le:le + n] = z[ls:ls + n] * (1 - v) + y[le:le + n] * v if n <= L else y[le:le + n]
    return z


def level_track(y, rate, hop=.05):
    h = max(1, int(hop * rate)); n = len(y) // h; return np.sqrt((y[:n * h].reshape(n, -1) ** 2).mean(axis=1)) + 1e-9, hop


def decay(y, rate, ls):
    """How fast the note is fading around the loop start, in dB per second."""
    if len(y) < .5 * rate: return 10.0
    e, hop = level_track(y, rate); d = 20 * np.log10(e); a, b = max(int(e.argmax()) + 1, int((ls / rate - .6) / hop)), int((ls / rate + 1.2) / hop); d = d[a:b]
    if len(d) < 6: return 10.0
    return float(np.clip(-np.polyfit(np.arange(len(d)) * hop, d, 1)[0], 1.5, 60))


def find(y, rate, f0, policy, count=3):
    """Three loops: natural first (long recording kept), then shorter ones that save space."""
    from .smartloop import Loop, measure
    if not f0 or len(y) < .3 * rate: return []            # too short to hold a loop
    e, hop = level_track(y, rate); pk = int(e.argmax()); floor = float(np.percentile(e, 3)) if len(e) > 20 else 0
    ok = np.flatnonzero((e > e.max() * 10 ** (-42 / 20)) & (e > 2 * floor)); ok = ok[ok >= pk]
    if not len(ok): return []
    end = min(len(y), int((ok[-1] + 1) * hop * rate)); first = pk * hop * rate; blend = int(max(.18, 6 / f0) * rate); w = _window(rate, f0)
    c0 = int(first + .1 * rate + w // 2); f, _ = _peaks(y[max(0, c0 - w):c0 + w].mean(axis=1), rate, f0)
    if not len(f): return []
    cs = np.arange(c0, max(c0 + 1, end - w // 2), max(1, int(.1 * rate)))                    # where the tone itself ends, not the room noise
    tone = np.array([np.sqrt((np.abs(_amps(y, c, w, f[:24], rate)) ** 2).sum() / 2 / y.shape[1]) for c in cs]); al = np.array([np.sqrt((y[max(0, c - w // 2):c + w // 2] ** 2).mean()) for c in cs])
    good = np.flatnonzero((tone > tone.max() * 10 ** (-42 / 20)) & (tone > .7 * al)); end = min(end, int(cs[good[-1]]) + w // 2) if len(good) else c0
    lo, hi = int(max(.35, 14 / f0) * rate), int(max(1.1, 30 / f0) * rate); out = []
    room = end - first; safe = first + .12 * rate + blend + w // 2
    for want in (min(3.0 * rate, .55 * room), min(1.6 * rate, .35 * room), min(.8 * rate, .2 * room)):
        s0 = int(max(first + want, safe)); top = min(hi, len(y) - s0 - int(.1 * rate) - 8)
        if top < 8 * rate / f0: continue
        best = None
        for s in range(s0, int(min(s0 + .1 * rate + 1, len(y) - top - 8)), max(1, int(.02 * rate))):      # avoid a moment where strings cancel
            c = s - blend // 3 - (blend - blend // 3) // 2; seg = y[max(0, c - w):c + w].mean(axis=1); f, h = _peaks(seg, rate, f0)
            if not len(f): continue
            near = [np.abs(_amps(y, c + int(d * rate), w, f, rate)).max(axis=1) for d in (-.3, -.15, .15, .3) if w // 2 < c + d * rate < len(y) - w // 2]; now = np.abs(_amps(y, c, w, f, rate)).max(axis=1)
            dev = float(np.sqrt((h * (20 * np.log10((now + 1e-9) / (np.exp(np.mean(np.log(np.array(near) + 1e-9), axis=0)) + 1e-9))).clip(-20, 20) ** 2).sum() / h.sum())) if near else 0
            if best is None or dev < best[0]: best = (dev, s, f, h)
        if not best: continue
        dev, s, f, h = best; Ls = np.arange(min(lo, top - 1), top); x = np.outer(Ls / rate, f); cents = 1200 * np.log2(np.maximum(np.round(x), .5) / x); i = int(((h ** 1.0 * cents ** 2).sum(axis=1) / h.sum()).argmin()); L = int(Ls[i]); err = float(np.sqrt((h * cents[i] ** 2).sum() / h.sum()))
        z = render_tail(y, rate, s, s + L, blend, f0); l = measure(z, rate, s, s + L, rate / f0, True, policy); l.metrics["cents"] = err; l.metrics["decay_db_s"] = decay(y, rate, s)
        a, b = (float(np.sqrt((v ** 2).mean())) for v in (z[s:s + L], y[max(0, s - blend - w // 2):s - blend // 3])); l.metrics["match_db"] = 20 * np.log10(max(a, 1e-9) / max(b, 1e-9)); l.crossfade, l.style = blend, "piano"
        l.failures = [q for q in l.failures if q != "loop shifts the pitch"] + (["loop shifts the pitch"] if err > 5 else []) + (["loop level does not match the note"] if abs(l.metrics["match_db"]) > 4 else []); l.passed = not l.failures; out.append(l)
    out.sort(key=lambda l: not l.passed); seen = []          # stable: the most natural passing loop stays first
    for l in out:
        if all(abs(l.start - o.start) > .15 * rate for o in seen): seen.append(l)
    return seen[:count]
