"""Loops for pads, strings and other held sounds that keep moving.

Detuned layers never line up again, so a plain crossfade smears or dips. Here the recording is split into its separate tones.
Along the loop each tone is turned and levelled by a tiny, gradual amount (less than half a cycle over the whole loop), so at
the end it is in step with the audio just before the loop start. Then a short crossfade joins two signals that already agree.
Everything before the loop start, attack included, stays exactly as recorded, and the movement inside the loop is kept.
"""
from __future__ import annotations
import numpy as np
from scipy import signal

MAX_TONES, MAX_FIX = 64, 12.0          # dB a tone may be levelled


def plateau(m, rate):
    """Where a sound holds: (first frame, last frame) after the attack and before the release, or None if it just decays."""
    h = max(1, int(.05 * rate)); n = len(m) // h
    if n < 14: return None
    e = 10 * np.log10(np.convolve(np.pad((m[:n * h].reshape(n, h) ** 2).mean(axis=1), 3, "edge"), np.ones(7) / 7, "valid") + 1e-12); top = np.percentile(e, 90); on = np.flatnonzero(e > top - 8)
    if e.max() < -70: return None
    a = b = on[0]; best = (0, 0, 0); run = on[0]
    for i, j in zip(on, list(on[1:]) + [10 ** 9]):
        if j - i > 5:                                       # a short dip in a moving pad is not its end
            if i - run > best[0]: best = (i - run, run, i)
            run = j
    _, a, b = best; peak = int(e[a:b + 1].argmax()) + a
    while b > a and e[b] < np.median(e[a:b + 1]) - 4: b -= 1       # leave the start of the release out
    if (b - a) * .05 < .8: return None
    x = np.arange(a, b + 1); lo = a + max(2, (b - a) // 8); slope = np.polyfit(np.arange(lo, b + 1) * .05, e[lo:b + 1], 1)[0] if b - lo > 5 else -99
    after = e[b + 1:b + 16]; fall = np.polyfit(np.arange(len(after)) * .05, after, 1)[0] if len(after) > 5 else -99
    if slope < -3.2 or fall > min(-3.0, 2.5 * slope): return None          # it never held: the same fade simply goes on
    return int(a * h), int(min(len(m), (b + 1) * h))


def _bands(P, hz):
    """Split a power spectrum between its strongest tones -> bin edges"""
    k = max(3, int(3 / hz)); s = np.convolve(P, np.ones(k) / k, "same"); i, _ = signal.find_peaks(s, height=s.max() * 1e-6, distance=max(1, int(12 / hz)))
    if not len(i): return [0, len(P)]
    i = np.sort(i[np.argsort(-s[i])[:MAX_TONES]]); return [0] + [int(a + s[a:b + 1].argmin()) for a, b in zip(i, i[1:])] + [len(P)]


def render_pad(y, rate, ls, le, blend, report=None):
    L = le - ls; n = int(min(blend, ls - 1, L // 2))
    if n < 32 or le > len(y): return y
    pad = min(int(.1 * rate), ls - n); a, b = ls - n - pad, min(len(y), le + int(.1 * rate)); seg = y[a:b].copy(); q = b - le
    if pad > 1: seg[:pad] *= (.5 - .5 * np.cos(np.linspace(0, np.pi, pad)))[:, None]
    if q > 1: seg[-q:] *= (.5 + .5 * np.cos(np.linspace(0, np.pi, q)))[:, None]
    N = 1 << int(np.ceil(np.log2(len(seg) + 1024))); F = np.fft.rfft(seg, N, axis=0); edge = _bands((np.abs(F) ** 2).sum(axis=1), rate / N); s0, e0 = ls - a, le - a; t = np.arange(s0, e0); u = (t - s0) / L; out = seg[s0:e0].copy(); w8 = np.hanning(n + 2)[1:-1]; fix = []
    for c in range(y.shape[1]):
        for lo, hi in zip(edge, edge[1:]):
            G = np.zeros(N, complex); G[lo:hi] = F[lo:hi, c] * 2; z = np.fft.ifft(G)[:len(seg)]; S, E = z[s0 - n:s0], z[e0 - n:e0]; ps, pe = (np.abs(S) ** 2 * w8).sum(), (np.abs(E) ** 2 * w8).sum()
            if ps + pe <= 0: continue
            phi = np.angle((S * np.conj(E) * w8).sum()); g = float(np.clip(10 * np.log10((ps + 1e-15) / (pe + 1e-15)), -MAX_FIX, MAX_FIX)); fix.append((max(ps, pe), g)); v = z[s0:e0]; out[:, c] += (v * (np.exp((g * np.log(10) / 20 + 1j * phi) * u) - 1)).real
    if report is not None and fix: w, g = np.array(fix).T; report["levelled_db"] = float(np.sqrt((np.sqrt(w) * g ** 2).sum() / np.sqrt(w).sum()))
    r = (.5 - .5 * np.cos(np.linspace(0, np.pi, n + 2)[1:-1]))[:, None]; out[-n:] = out[-n:] * (1 - r) + y[ls - n:ls] * r; z = y.copy(); z[ls:le] = out
    k = min(len(y) - le, int(.05 * rate))            # only heard by players that ignore the loop
    if k > 1: v = np.linspace(0, 1, k)[:, None]; z[le:le + k] = y[ls:ls + k] * (1 - v) + y[le:le + k] * v
    return z


def seam(z, rate, ls, le):
    """How noticeable the return is: change of tone across it, against the changes the pad makes by itself. 1 = no different."""
    h = int(.08 * rate); m = z.mean(axis=1) if z.shape[1] > 1 else z[:, 0]; x = np.concatenate([m[ls:le]] * 2); E = np.geomspace(60, min(12000, .45 * rate), 25)
    def f(a): p = np.abs(np.fft.rfft(x[a:a + h] * np.hanning(h))) ** 2; q = np.searchsorted(np.fft.rfftfreq(h, 1 / rate), E); return 10 * np.log10(np.maximum(np.add.reduceat(p, np.minimum(q[:-1], len(p) - 1)), p.sum() * 1e-5) + 1e-15)
    L = le - ls; own = [np.sqrt(((f(a) - f(a + h)) ** 2).mean()) for a in range(0, L - 2 * h, h)]; at = np.sqrt(((f(L - h) - f(L)) ** 2).mean()); return float(at / max(np.percentile(own, 90) if own else 0, .5))


def dip(z, y, rate, ls, le, blend):
    """How far single tones sink in the middle of the blend, in dB, compared with just before it and after the return."""
    n = min(blend, (le - ls) // 2, ls); k = max(256, n // 2); mid = le - n // 2; hz = rate / k; E = np.geomspace(max(60, 2 * hz), min(12000, .45 * rate), 25)
    def f(x): x = x.mean(axis=1)[:k]; p = np.abs(np.fft.rfft(x * np.hanning(len(x)), k)) ** 2; q = np.minimum(np.searchsorted(np.fft.rfftfreq(k, 1 / rate), E), len(p) - 1); return np.add.reduceat(p, q[:-1])
    a, b = f(y[mid - k // 2:mid + k // 2]), f(y[mid - (le - ls) - k // 2:mid - (le - ls) + k // 2]); want = np.sqrt(a * b) + 1e-15; have = f(z[mid - k // 2:mid + k // 2]) + 1e-15; w = np.sqrt(want); d = np.minimum(0, 10 * np.log10(have / want)).clip(-24, 0); return float(-(w * d).sum() / w.sum())


def find(y, rate, policy, count=3):
    from .smartloop import Loop, measure
    m = y.mean(axis=1) if y.shape[1] > 1 else y[:, 0]; hold = plateau(m, rate)
    if not hold: return []
    h = int(.1 * rate); A, B = hold; E = np.geomspace(50, min(12000, .45 * rate), 29); n = (min(len(m), B + h) - h) // h; q = np.searchsorted(np.fft.rfftfreq(2 * h, 1 / rate), E)
    P = np.array([np.add.reduceat(np.abs(np.fft.rfft(m[i * h:(i + 2) * h] * np.hanning(2 * h), 2 * h)) ** 2, np.minimum(q[:-1], h)) for i in range(max(0, min(n, len(m) // h - 1)))])
    if len(P) < 8: return []
    P = np.array([P[max(0, i - 1):i + 2].mean(axis=0) for i in range(len(P))]); D = 10 * np.log10(P / P.max() + 1e-5); W = np.sqrt(P.mean(axis=0) / P.mean(axis=0).max()); first = max(A / h + 3.5, 4); last = B / h - .5; out = []; C = []
    short = 10 if last - first > 14 else 5                 # a pad loop under a second flutters
    for s in np.arange(np.ceil(first), last - short):
        for e in np.arange(s + short, np.floor(last) + 1):
            i, j = int(s) - 1, min(int(e) - 1, len(D) - 1); d = D[i] - D[j]; miss = np.sqrt((W * d ** 2).sum() / W.sum()); C.append((miss - 3 * np.log2((e - s) / 5), int(s), int(e)))
    for _, s, e in sorted(C):
        if len(out) >= count: break
        if any(abs(s - a) < 4 and abs(e - b) < 5 for a, b in ((round(l.start / h), round(l.end / h)) for l in out)): continue
        ls, le = s * h, e * h; blend = int(min(.35 * rate, .3 * (le - ls), ls - 2)); rep = {}; z = render_pad(y, rate, ls, le, blend, rep); l = measure(z, rate, ls, le, None, False, policy); l.crossfade, l.style = blend, "pad"; l.metrics.update(rep); l.metrics["seam"] = seam(z, rate, ls, le); l.metrics["dip"] = dip(z, y, rate, ls, le, blend)
        l.failures = [f for f in l.failures if f not in ("tone changes across the loop", "level changes across the loop")] + (["the return is noticeable"] if l.metrics["seam"] > 1.5 else []) + (["tone changes too much between start and end"] if rep.get("levelled_db", 0) > 8 else []) + (["tones sink during the blend"] if l.metrics["dip"] > 2 else []); l.passed = not l.failures; out.append(l)
    return sorted(out, key=lambda l: not l.passed)
