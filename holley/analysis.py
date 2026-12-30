"""Level, pitch and spectrum measurement plus a rule-based sound-type guess."""
from __future__ import annotations
import math
import numpy as np
from scipy import signal
from scipy.ndimage import uniform_filter1d

NOTE = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
KINDS = {
    "single_cycle": "Single-cycle / very short tone", "bass": "Bass", "lead": "Lead / brass",
    "organ": "Organ / steady synth", "strings": "Strings / pad", "piano": "Piano / plucked", "bell": "Bell / plays whole, rings on", "struck": "Piano / plays whole, stops on release",
    "wind": "Wind / choir / evolving", "drum": "Drum / short transient", "noise": "Noise / ambience",
}


def note_name(m: int) -> str: return f"{NOTE[int(m) % 12]}{int(m) // 12 - 1}"
def db(x) -> float: return 20 * math.log10(max(float(x), 1e-10))
def hz_to_midi(f, a4=440.0) -> float: return 69 + 12 * math.log2(f / a4)


def mono(x):
    x = np.asarray(x, np.float64)
    if x.ndim == 1: return x
    m = x.mean(axis=1)
    if x.shape[1] > 1:                     # average nearly cancels: use the louder channel
        p = np.sqrt((x ** 2).mean(axis=0))
        if np.sqrt((m ** 2).mean()) < 0.3 * p.max(): return x[:, int(p.argmax())]
    return m


def envelope(m, rate, ms=10.0):
    """Moving RMS sampled every `hop` frames -> (values, hop)."""
    w = max(8, int(rate * ms / 1000)); hop = max(1, w // 2)
    e = np.sqrt(np.maximum(uniform_filter1d(m * m, w, mode="nearest"), 0))
    return e[::hop], hop


def levels(x, rate) -> dict:
    x = np.asarray(x, np.float64)
    if x.ndim == 1: x = x[:, None]
    peak = float(np.abs(x).max()); rms = float(np.sqrt((x ** 2).mean()))
    tp = peak
    if len(x) > 16:
        # 4x oversampled around the loudest region of each channel is enough for a peak estimate
        for c in range(x.shape[1]):
            blk = 4096; idx = np.argsort(np.abs(x[:, c]))[-32:]
            for b in {int(i) // blk for i in idx}:
                seg = x[max(0, b * blk - 64):(b + 1) * blk + 64, c]
                tp = max(tp, float(np.abs(signal.resample_poly(seg, 4, 1)).max()))
    clip = int(np.count_nonzero(np.abs(x) >= 0.99996))
    out = dict(peak_db=db(peak), rms_db=db(rms), true_peak_db=db(tp), dc=float(x.mean()),
               crest_db=db(peak) - db(rms) if rms > 1e-10 else 0.0, clipped=clip, silent=peak < 1e-5)
    if x.shape[1] == 2 and rms > 1e-9:
        l, r = x[:, 0], x[:, 1]; d = math.sqrt(float((l * l).sum() * (r * r).sum()))
        out["stereo_correlation"] = float((l * r).sum() / d) if d > 1e-12 else 0.0
    return out


def _cmnd(frames, W, tmax):
    """Cumulative-mean-normalised difference (YIN) for each row."""
    n = frames.shape[1]; nfft = 1 << (n + W).bit_length()
    A = np.fft.rfft(frames[:, :W], nfft); B = np.fft.rfft(frames, nfft)
    r = np.fft.irfft(np.conj(A) * B, nfft)[:, :tmax + 1]
    c = np.concatenate([np.zeros((len(frames), 1)), np.cumsum(frames ** 2, axis=1)], axis=1)
    e = c[:, W:W + tmax + 1] - c[:, :tmax + 1]
    d = np.maximum(e[:, :1] + e - 2 * r, 0); d[:, 0] = 0
    cs = np.cumsum(d, axis=1); tau = np.arange(tmax + 1)
    out = np.ones_like(d); ok = cs > 1e-20
    np.divide(d * tau, cs, out=out, where=ok); out[:, 0] = 1
    return out


def _parab(a, b, c):
    q = a - 2 * b + c
    return 0.0 if abs(q) < 1e-18 else float(np.clip(0.5 * (a - c) / q, -0.5, 0.5))


def _refine(seg, P):
    """Sharpen a period by matching the wave against itself many periods later."""
    m = 2
    while True:
        lag = P * m; W = min(len(seg) - int(lag) - 4, max(256, int(4 * P)))
        if W < max(64, 1.5 * P) or m > 64: return P
        r = max(1, int(math.ceil(P * 0.02 + 1))); k0 = int(round(lag))
        lags = np.arange(max(1, k0 - r - 1), k0 + r + 2); lags = lags[lags + W < len(seg)]
        if len(lags) < 3: return P
        a = seg[:W]; D = np.array([((a - seg[k:k + W]) ** 2).sum() for k in lags])
        j = int(D.argmin())
        if j in (0, len(D) - 1) or D[j] > 0.15 * 2 * (a * a).sum(): return P
        P = (lags[j] + _parab(D[j - 1], D[j], D[j + 1])) / m
        m *= 2


def pitch(x, rate, fmin=20.0, fmax=5000.0, a4=440.0) -> dict:
    m = mono(x); m = m - m.mean(); n = len(m)
    none = dict(f0=None, confidence=0.0, pitched=False, midi=None, cents=None, stability_cents=None,
                octave_warning=False)
    if n < 32 or np.abs(m).max() < 1e-5: return none
    fmin = max(fmin, 2.2 * rate / n)
    tmax = min(int(rate / fmin) + 2, n // 2); tmin = max(2, int(rate / min(fmax, rate / 4)))
    if tmax <= tmin + 2: return none
    W = int(np.clip(2 * tmax, 1024, 8192)); W = max(16, min(W, n - tmax - 1)); size = W + tmax + 1
    env, hop = envelope(m, rate)
    loud = np.flatnonzero(env > env.max() * 0.03) * hop
    a, b = int(loud[0]), int(min(n, loud[-1] + hop))
    if b - a < size: a, b = 0, n
    a = min(a + int(0.08 * (b - a)), max(a, b - size))          # step past the strike
    count = int(np.clip((b - size - a) / (size / 4) + 1, 1, 48))
    pos = np.unique(np.linspace(a, max(a, b - size), count).astype(int))
    fr = np.stack([m[p:p + size] for p in pos]); D = _cmnd(fr, W, tmax)
    f, conf = [], []
    for row, p in zip(D, pos):
        z = row[tmin:tmax]; under = np.flatnonzero(z < max(0.12, z.min() * 1.5 if z.min() < .3 else 0))
        t = int(under[0]) if len(under) else int(z.argmin())
        while t + 1 < len(z) and z[t + 1] < z[t]: t += 1
        t += tmin
        P = t + _parab(row[t - 1], row[t], row[t + 1]) if 1 < t < tmax else float(t)
        c = 1 - float(row[t])
        if c > 0.8: P = _refine(m[p:min(n, p + max(size, int(rate * 0.35)))], P)
        f.append(rate / P); conf.append(max(0.0, c))
    f, conf = np.array(f), np.array(conf); good = conf > 0.7
    if not good.any():
        none["confidence"] = float(np.median(conf)); return none
    f0 = float(np.median(f[good]))
    dev = 1200 * np.log2(f[good] / f0); stab = float(np.median(np.abs(dev)))
    w = np.sqrt((fr ** 2).mean(axis=1)) + 1e-12                  # a quiet, noisy tail says little about the note
    near = float((w * ((np.abs(1200 * np.log2(f / f0)) < 120) & good)).sum() / w.sum())
    confidence = float(np.median(conf[good]) * near)
    mid = hz_to_midi(f0, a4); root = int(np.clip(round(mid), 0, 127))
    # energy sitting half-way between harmonics suggests the true note is an octave lower
    seg = m[a:b][:1 << 16]; sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    def e(fr_):
        k = fr_ * len(seg) / rate; w = max(2, int(0.02 * k)); k = int(k)
        return sp[max(0, k - w):k + w + 1].sum() if k + w < len(sp) else 0.0
    h = sum(e(f0 * i) for i in range(1, 6)); s = sum(e(f0 * (i - .5)) for i in range(1, 6))
    return dict(f0=f0, confidence=confidence, pitched=bool(confidence > 0.6 and stab < 60 or good.sum() >= 5 and stab < 8),
                midi=root, cents=float((mid - root) * 100), stability_cents=stab,
                octave_warning=bool(s > 0.05 * h))


def spectrum(x, rate, size=8192):
    """Averaged Hann magnitude spectrum in dBFS -> (freqs, dB)."""
    m = mono(x); size = int(min(size, max(64, len(m))))
    hop = max(size // 2, (len(m) - size) // 40 or 1); w = np.hanning(size); acc = 0; k = 0
    for p in range(0, max(1, len(m) - size + 1), hop):
        s = m[p:p + size]
        if len(s) < size: s = np.pad(s, (0, size - len(s)))
        acc = acc + (np.abs(np.fft.rfft(s * w)) * 2 / w.sum()) ** 2; k += 1
    return np.fft.rfftfreq(size, 1 / rate), 10 * np.log10(acc / k + 1e-14)


def classify(x, rate, p: dict) -> dict:
    m = mono(x); n = len(m); dur = n / rate
    env, hop = envelope(m, rate, 20 if dur > .2 else 5)
    pk = float(env.max())
    if pk < 1e-5: return dict(kind="noise", confidence=0.0, reason="Silent file")
    ip = int(env.argmax()); e = 20 * np.log10(env / pk + 1e-6)
    active = np.flatnonzero(e > -50); end = int(active[-1]); body = e[ip:end + 1]
    q = lambda t: float(np.median(body[int(t * .9 * (len(body) - 1)):int(t * (len(body) - 1)) + 1]))
    fall = -q(0.75) if len(body) > 4 else 0.0
    attack = float(np.argmax(e > -6)) * hop / rate
    first = body[:max(2, int(.25 * len(body)))]; wob = float(np.std(np.diff(body[len(body) // 6:int(len(body) * .8)]))) if len(body) > 12 else 0
    if p["pitched"]:
        f0 = p["f0"]
        if n * f0 / rate <= 8 or dur < 0.06:
            return dict(kind="single_cycle", confidence=.9, reason=f"Only {n * f0 / rate:.1f} periods long")
        if fall > 9:
            from .padloop import plateau
            hold = plateau(m, rate)
            if hold and f0 < 2000: return dict(kind="strings", confidence=.7, reason=f"Holds until {hold[1] / rate:.1f} s, then is released")
            tail = float(np.sqrt((m[-max(1, n // 40):] ** 2).mean()))
            if dur <= 12 and tail < pk * 10 ** (-40 / 20) and max(f0, partials(m, rate)[0][0]) >= 110: return dict(kind="bell", confidence=.7, reason="Rings and fades to silence within the recording, so it plays whole")
            if f0 < 110: return dict(kind="bass", confidence=.6, reason="Low pitch that decays")
            return dict(kind="piano", confidence=.7, reason=f"Falls {fall:.0f} dB after the attack")
        if f0 < 110 and dur < 3: return dict(kind="bass", confidence=.6, reason="Low, sustained pitch")
        if attack > .12 or (dur > 2.5 and wob > .12):
            return dict(kind="strings", confidence=.6, reason=f"Slow attack ({attack * 1000:.0f} ms) or moving level")
        if p["stability_cents"] > 6: return dict(kind="wind", confidence=.5, reason="Pitch moves like vibrato")
        if wob < .05: return dict(kind="organ", confidence=.6, reason="Very steady level and pitch")
        return dict(kind="lead", confidence=.5, reason="Sustained tone with a quick attack")
    if fall > 9 or dur < .25:
        return dict(kind="drum", confidence=.8, reason="No steady pitch and a fast decay")
    return dict(kind="noise", confidence=.6, reason="No steady pitch, steady level")


def partials(m, rate, count=12):
    """Strongest tones after the strike -> [(Hz, dB below the strongest)], strongest first."""
    a = min(int(.05 * rate), len(m) // 4); y = m[a:a + int(1.5 * rate)]; nf = 1 << int(np.ceil(np.log2(max(len(y), 16) * 4))); s = np.abs(np.fft.rfft(y * np.hanning(len(y)), nf)) + 1e-12
    i, _ = signal.find_peaks(s, height=s.max() * 10 ** (-32 / 20), distance=max(1, int(25 * nf / rate))); i = i[(i > 1) & (i < len(s) - 1)]
    if not len(i): i = np.array([min(max(int(s.argmax()), 1), len(s) - 2)])
    i = i[np.argsort(-s[i])[:count]]; l, c, h = (np.log(s[i + k]) for k in (-1, 0, 1)); f = (i + .5 * (l - h) / (l - 2 * c + h - 1e-12)) * rate / nf; return [(float(q), float(20 * np.log10(s[k] / s[i[0]]))) for q, k in zip(f, i)]


def tune_to(L, want):
    """Tuning against a known note from all its overtones, loudest counting most, or None if the note is not in the sound."""
    if not any(d > -30 and abs(1200 * np.log2(f / want)) < 60 for f, d in L): return None
    c = sorted((1200 * np.log2(f / want / k), 10 ** (d / 20)) for f, d in L if (k := round(f / want)) and k <= 12 and abs(1200 * np.log2(f / want / k)) < 40) or [(next(1200 * np.log2(f / want) for f, _ in L if abs(1200 * np.log2(f / want)) < 60), 1)]
    w = np.cumsum([g for _, g in c]); return float(c[int(np.searchsorted(w, w[-1] / 2))][0])


def bell_root(m, rate, p, named, a4):
    """Bells have uneven overtones that mislead a pitch detector. Use the note in the file name when a real overtone confirms
    it. Without one, a pitch that no overtone supports is replaced by the strongest overtone and marked for checking."""
    L = partials(m, rate); near = lambda hz: next((f for f, _ in L if abs(1200 * np.log2(f / hz)) < 60), None)
    want = a4 * 2 ** ((named - 69) / 12) if named is not None else 0
    if named is not None and named == p["midi"] and p["confidence"] > .8: return
    if named is not None and (c := tune_to(L, want)) is not None: f, src = want * 2 ** (c / 1200), "name"
    elif named is None and not near(p["f0"]): f, src = L[0][0], "overtone"
    else: return
    k = 69 + 12 * np.log2(f / a4); r = named if src == "name" else int(round(k)); p.update(yin=p["f0"], f0=f, midi=int(r), cents=float((k - r) * 100), source=src, octave_warning=src != "name")


def _drops_in_pitch(x, rate, f0) -> bool:
    """True for kicks and toms: short, fast-decaying, starting well above their final pitch."""
    m = mono(x); n = len(m)
    if n > .9 * rate: return False
    env, hop = envelope(m, rate, 10); ip = int(env.argmax())
    if not np.any(env[ip:ip + int(.35 * rate / hop)] < env[ip] * .2): return False
    y = signal.sosfiltfilt(signal.butter(2, min(.45 * rate, 4 * f0), fs=rate, output="sos"), m)
    z = np.flatnonzero(np.diff(np.signbit(y).astype(np.int8)) != 0)
    return len(z) > 8 and (z[3] - z[0]) * 1.4 < np.median(z[4:][3:] - z[4:][:-3])


def analyze(x, rate, a4=440.0, named=None) -> dict:
    p = pitch(x, rate, a4=a4)
    if p["pitched"] and _drops_in_pitch(x, rate, p["f0"]):
        p["pitched"] = False
        return dict(levels=levels(x, rate), pitch=p, a4=a4,
                    kind=dict(kind="drum", confidence=.7, reason="Short hit whose pitch drops"))
    if not p["pitched"] and named is not None and named >= 36 and len(x) > .8 * rate:      # a bell can hide its pitch completely
        want = a4 * 2 ** ((named - 69) / 12)
        if any(abs(1200 * np.log2(f / want)) < 40 and d > -12 for f, d in partials(mono(x), rate)): q = dict(p, pitched=True, f0=p["f0"] or want, stability_cents=0.0); p = dict(q, midi=named, cents=0.0, confidence=min(p["confidence"], .5)) if classify(x, rate, q)["kind"] in ("bell", "strings") else p
    k = classify(x, rate, p)
    if named is not None and p["pitched"] and k["kind"] not in ("bell", "drum") and (named - p["midi"]) % 12 == 0 and (named != p["midi"] or p["confidence"] < .8):      # an octave apart: believe the name if that note sounds
        want = a4 * 2 ** ((named - 69) / 12); c = tune_to([q for q in partials(mono(x), rate) if q[1] > -20], want)
        if c is not None: hit = want * 2 ** (c / 1200); p.update(yin=p["f0"], f0=hit, midi=int(named), cents=float((69 + 12 * np.log2(hit / a4) - named) * 100), source="name", octave_warning=False); k = classify(x, rate, p)
    if k["kind"] == "bell":
        bell_root(mono(x), rate, p, named, a4); L = [(f / p["f0"], 10 ** (d / 10)) for f, d in partials(mono(x), rate)]
        k["harmonic"] = sum(g for r, g in L if round(r) and abs(1200 * np.log2(r / round(r))) < 35) / sum(g for _, g in L)
    return dict(levels=levels(x, rate), pitch=p, kind=k, a4=a4)
