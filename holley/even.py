"""Even out a multisampled instrument, mainly pianos.

Every note's loudness and overtone balance is measured. A smooth curve is fitted across the keyboard, so the natural change
from bass to treble stays, and only a note's distance from that curve is corrected, with limits. Each velocity layer is
handled on its own. Originals are untouched: the correction lives in the recipe.
"""
from __future__ import annotations
import copy
import numpy as np
from scipy import signal
from .pianoloop import _peaks

CENTRES = np.geomspace(30, 14000, 28)                         # where the correction filter is set, in Hz
PARTIALS = np.array([1, 2, 3, 4, 5.5, 8, 11, 16, 22, 32])       # where notes are compared: overtones move with the pitch
MIN_NOTES = 5
MAX_GAIN, MAX_BOOST, MAX_CUT, TONE = 9.0, 6.0, 9.0, .8        # dB limits, and how much of a tone difference to remove
FAR = 4                                                      # semitones a piano sample can be moved before it shows


def _a_weight(f):
    f = np.maximum(f, 1.0) ** 2; return (12194 ** 2 * f ** 2 / ((f + 20.6 ** 2) * np.sqrt((f + 107.7 ** 2) * (f + 737.9 ** 2)) * (f + 12194 ** 2))) ** 2 * 1.5849


def onset(y, rate):
    m = np.abs(y).max(axis=1); return int(np.argmax(m > m.max() * 10 ** (-32 / 20))) if m.max() > 0 else 0


def filter_taps(tone, rate, n=2048):
    """Minimum-phase filter through the wanted dB values, so nothing sounds before the strike."""
    f = np.fft.rfftfreq(4 * n, 1 / rate); g = np.interp(np.log(np.maximum(f, 20)), np.log(CENTRES), tone) * np.log(10) / 20
    c = np.fft.irfft(g); m = len(c) // 2; c[1:m] *= 2; c[m + 1:] = 0; h = np.fft.irfft(np.exp(np.fft.rfft(c)))[:n]; h[-n // 4:] *= np.cos(np.linspace(0, np.pi / 2, n // 4)) ** 2; return h


def apply(y, rate, gain_db, tone):
    if len(tone): y = signal.fftconvolve(y, filter_taps(tone, rate)[:, None], axes=0)[:len(y)]
    return y * 10 ** (gain_db / 20) if gain_db else y


def measure(y, rate, f0):
    """-> (loudness in dB, level in dB around each of PARTIALS, NaN where the note has nothing there)"""
    a = onset(y, rate); seg = y[a:a + int(1.0 * rate)].mean(axis=1)
    if np.abs(seg).max() < 1e-6: seg = y[a:a + int(1.0 * rate), 0]
    s = np.abs(np.fft.rfft(seg)) ** 2; f = np.fft.rfftfreq(len(seg), 1 / rate); loud = 10 * np.log10((s * _a_weight(f)).sum() / len(seg) / max(len(seg), 1) + 1e-15)
    p, m = _peaks(seg[int(.015 * rate):], rate, f0); db = 20 * np.log10(m / len(seg) + 1e-12); keep = db > db.max() - 60 if len(db) else []; p, db = p[keep], db[keep]
    if not len(p): return loud, np.full(len(PARTIALS), np.nan)
    w = np.exp(-.5 * (np.log2(PARTIALS[:, None] * f0 / p[None]) / .22) ** 2); t = w.sum(axis=1); return loud, np.where(t > .5, (w * db).sum(axis=1) / np.maximum(t, 1e-9), np.nan)


def curve(x, v):
    """Smooth trend across the keys that a few odd notes cannot pull away. None if there are too few notes."""
    ok = np.isfinite(v); n = int(ok.sum())
    if n < MIN_NOTES: return None
    X, V = x[ok], v[ok]; c, s = X.mean(), max(np.ptp(X) / 2, 1); d = min(3, (n - 1) // 4); A = np.vander((X - c) / s, d + 1); w = np.ones(n)
    for _ in range(25):
        k = np.linalg.lstsq(A * w[:, None], V * w, rcond=None)[0]; r = V - A @ k; mad = max(np.median(np.abs(r - np.median(r))) * 1.4826, .25); w = np.sqrt(np.clip(1 - (r / (4 * mad)) ** 2, 0.001, 1) ** 2)
    return np.vander((x - c) / s, d + 1) @ k


def spread(x, loud, tone):
    """How far each note is from its neighbours' trend -> (volume dB, tone dB RMS)"""
    c = curve(x, loud); dl = loud - c if c is not None else np.zeros(len(x)); D = np.full(tone.shape, np.nan)
    for j in range(tone.shape[1]):
        q = curve(x, tone[:, j])
        if q is not None: D[:, j] = tone[:, j] - q
    ok = np.isfinite(D); top = np.where(ok, tone, -300).max(axis=1, keepdims=True); W = np.where(ok, 10 ** ((np.nan_to_num(tone, nan=-300) - top) / 40), 0); D0 = np.where(ok, D, 0)      # faint bands matter less
    t = np.maximum(W.sum(axis=1, keepdims=True), 1e-9); R = D0 - (W * D0).sum(axis=1, keepdims=True) / t; return dl, np.sqrt((W * R ** 2).sum(axis=1) / t[:, 0]), D


def plan(p, assets, zones, amount=1.0, progress=lambda i, n: True):
    """assets: {id: Asset} (may be edited copies). -> dict(recipes={id: Recipe}, rows, before, after, few)"""
    import warnings
    from .card.build import velocity_layers
    from .recipe import carry_loop, out_rate
    layers = velocity_layers([z for z in zones if assets[z.asset].recipe.pitched]); out, rows, few, peak = {}, [], [], 0.0; total = sum(len(L[2]) for L in layers) * 2; step = 0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for n, (lv, hv, Z) in enumerate(layers):
            Z = sorted({z.asset: z for z in Z}.values(), key=lambda z: assets[z.asset].recipe.root); R, Y = [], []
            for z in Z:
                if not progress(step, total): raise InterruptedError("Cancelled")
                step += 1; a = assets[z.asset]; r = copy.copy(a.recipe); r.even_db, r.even_tone = 0.0, []; q = copy.copy(r); q.loop_style, q.loop_start, q.loop_end, q.crossfade_ms = "oneshot", 0, 0, 0.0; y = p.processed(a, q); rate = out_rate(r, a.rate)
                lead = onset(y, rate) - int(.003 * rate)
                if lead > .006 * rate and a.loop_state not in ("locked", "manual"):        # strikes that start late feel uneven too
                    old = copy.copy(r); r.trim_start += int(lead * a.rate / rate); carry_loop(old, r, a.frames, a.rate); y = y[int(lead * a.rate / rate) * rate // a.rate:]
                R.append(r); Y.append((y, rate))
            x = np.array([r.root + r.cents / 100 for r in R], float); M = [measure(y, k, r.f0) for (y, k), r in zip(Y, R)]; loud = np.array([m[0] for m in M]); tone = np.array([m[1] for m in M]); dl, dt, D = spread(x, loud, tone); goal = curve(x, loud); after = M
            if goal is None: few.append(len(Z))
            else:
                for i, r in enumerate(R):
                    d = D[i]; ok = np.isfinite(d)
                    if ok.sum() >= 2:
                        w = 10 ** ((tone[i][ok] - tone[i][ok].max()) / 40); t = np.clip(-(d[ok] - (w * d[ok]).sum() / w.sum()) * TONE * amount, -MAX_CUT, MAX_BOOST)
                        lf = np.log2(PARTIALS[ok] * r.f0); t = np.interp(np.log2(CENTRES), np.r_[lf[0] - 2, lf, lf[-1] + 1.5], np.r_[0, t, 0])      # fades out beyond the overtones that were compared
                        if np.abs(t).max() > .3: r.even_tone = [round(float(v), 2) for v in t]
                    now = measure(apply(Y[i][0], Y[i][1], 0, r.even_tone), Y[i][1], r.f0)[0]; r.even_db = round(float(np.clip((loud[i] + (goal[i] - loud[i]) * amount) - now, -MAX_GAIN, MAX_GAIN)), 2)
                after = []
                for (y, k), r in zip(Y, R):
                    if not progress(min(step, total - 1), total): raise InterruptedError("Cancelled")
                    step += 1; after.append(measure(apply(y, k, r.even_db, r.even_tone), k, r.f0))
            top = max([np.abs(apply(y, k, r.even_db, r.even_tone)).max() for (y, k), r in zip(Y, R)], default=0); peak = max(peak, float(top)); dl2, dt2, _ = spread(x, np.array([m[0] for m in after]), np.array([m[1] for m in after]))
            for i, (z, r) in enumerate(zip(Z, R)):
                up, down = max(0, min(z.hi, 108) - r.root), max(0, r.root - max(z.lo, 21)); out[z.asset] = r; rows.append(dict(asset=z.asset, name=assets[z.asset].name, root=r.root, layer=n, volume=float(dl[i]), volume_after=float(dl2[i]), tone=float(dt[i]), tone_after=float(dt2[i]), up=up, down=down, limited=abs(r.even_db) >= MAX_GAIN - .01))
    if peak > .97 and not few:                             # lower every note together, so nothing clips and the balance stays
        for r in out.values(): r.even_db = round(r.even_db - 20 * float(np.log10(peak / .97)), 2)
    rms = lambda k: float(np.sqrt(np.mean([q[k] ** 2 for q in rows]))) if rows else 0.0
    return dict(recipes=out, rows=rows, few=few, volume=(rms("volume"), rms("volume_after")), tone=(rms("tone"), rms("tone_after")), gaps=gaps(rows))


def gaps(rows):
    """Notes worth recording: the middle of every stretch wider than a piano sample can cover."""
    out = []
    for n in sorted({q["layer"] for q in rows}):
        r = sorted(q["root"] for q in rows if q["layer"] == n)
        out += [(a + b) // 2 for a, b in zip(r, r[1:]) if b - a > 2 * FAR + 1]
        if r and r[0] - 21 > FAR: out.append(max(21, r[0] - 2 * FAR))
        if r and 108 - r[-1] > FAR + 3: out.append(min(108, r[-1] + 2 * FAR))
    return sorted(set(out))
