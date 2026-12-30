"""Smart Loop: find, measure and rank loop points on the rendered audio."""
from __future__ import annotations
from dataclasses import dataclass, asdict, field
import math
import numpy as np
from scipy import signal
from .analysis import mono, envelope
from .loopstyles import crossfade_loop

WEIGHTS = dict(wave=.35, slope=.15, rms=.15, spectral=.20, duration=.15)
GATES = dict(jump=0.02, corr=0.98, rms_tonal=0.5, rms_texture=1.0, cents=5.0, spectral=2.0)
LSB16 = 1 / 32768


@dataclass
class Policy:
    skip: float      # fraction of the sound treated as attack
    lo: float        # preferred loop length, seconds
    hi: float
    longer: float    # how strongly longer loops are preferred, 0-1


POLICY = {
    "single_cycle": Policy(0, 0, .06, 0), "bass": Policy(.3, .05, .5, .3), "lead": Policy(.3, .05, .5, .3),
    "organ": Policy(.18, .04, .5, .3), "strings": Policy(.4, .5, 2.5, 1), "piano": Policy(.35, .3, 1.5, .5),
    "wind": Policy(.35, .4, 2.0, .8), "noise": Policy(.1, .5, 3.0, 1),
}


@dataclass
class Loop:
    start: int
    end: int
    score: float = 0.0             # 0-100, higher is better
    passed: bool = False
    crossfade: int = 0             # frames of crossfade needed to reach this result
    style: str = "forward"
    metrics: dict = field(default_factory=dict)
    failures: list = field(default_factory=list)

    def to_dict(self): return asdict(self)


def _bands(seg, rate):
    n = len(seg); sp = np.zeros(n // 2 + 1)
    for c in range(seg.shape[1]): sp += np.abs(np.fft.rfft(seg[:, c] * np.hanning(n))) ** 2
    f = np.fft.rfftfreq(n, 1 / rate); edges = np.geomspace(max(40, 3 * rate / n), rate * .47, 17)
    idx = np.searchsorted(f, edges); cs = np.concatenate([[0], np.cumsum(sp)])
    return np.array([cs[b] - cs[a] if b > a else 0 for a, b in zip(idx[:-1], idx[1:])])


def measure(x, rate, start, end, period=None, tonal=True, policy: Policy | None = None) -> Loop:
    """Score one loop. x is (frames, channels); all channels are judged together."""
    if x.ndim == 1: x = x[:, None]
    N, L = len(x), end - start
    if not (0 <= start < end <= N) or L < 4: raise ValueError("Loop lies outside the audio")
    w = int(np.clip(2 * period, 32, 4096)) if (tonal and period) else 1024
    w = min(w, L); have = min(w, start)
    loop = x[start:end]
    # level around the seam, never below ~-80 dBFS so silence cannot divide by zero
    ref = max(float(np.sqrt((x[end - w:end] ** 2).mean())), 1e-4)
    m = {}
    if have >= 8:                           # what precedes the start vs what precedes the end
        a, b = x[start - have:start], x[end - have:end]
        den = math.sqrt(float((a * a).sum() * (b * b).sum()))
        m["corr"] = float((a * b).sum()) / den if den > 1e-12 else 0.0
        wave = float(np.sqrt(((a - b) ** 2).mean() / max((a * a).mean() + (b * b).mean(), 1e-12)))
        jump = float(np.abs(a[-1] - b[-1]).max())
        sa, sb = a[-1] - a[-2], b[-1] - b[-2]
    else:                                   # loop starts at frame 0: predict the next frame instead
        pred = 4 * x[end - 1] - 6 * x[end - 2] + 4 * x[end - 3] - x[end - 4]
        jump = float(np.abs(pred - loop[0]).max()); m["corr"] = None; wave = min(1, jump / ref)
        sa, sb = loop[1] - loop[0], x[end - 1] - x[end - 2]
    m["jump"] = jump / ref
    sl = float(np.sqrt((np.diff(x[end - w:end], axis=0) ** 2).mean())) + 1e-9
    m["slope"] = float(np.abs(sa - sb).max()) / (2.8 * sl)
    lw = int(max(rate * (.05 if tonal else .15), 4 * (period or 0)))
    if L >= 2 * lw: head, tail = loop[:lw], loop[-lw:]
    else:                                   # short loop: compare stretches exactly one loop apart
        lw = min(lw, start); head, tail = x[start - lw:start], x[end - lw:end]
        if lw < 64: head, tail = loop[:L // 2], loop[-(L // 2):]
        if lw < 64 and tonal: head = tail = loop
    r0, r1 = (float(np.sqrt((s ** 2).mean())) for s in (head, tail))
    m["rms_db"] = abs(20 * math.log10(max(r0, 1e-9) / max(r1, 1e-9))); m["spectral_db"] = 0.0
    if len(head) >= 128:
        A, B = _bands(head, rate), _bands(tail, rate); top = max(A.max(), B.max(), 1e-20)
        on = np.maximum(A, B) > top * 1e-4
        d = 10 * np.log10((A[on] + top * 1e-7) / (B[on] + top * 1e-7))
        m["spectral_db"] = float(np.sqrt((d ** 2).mean())) if on.any() else 99.0       # silence is not a usable loop
    m["cents"] = None
    if tonal and period:
        k = max(1, round(L / period)); m["cycles"] = k
        m["cents"] = 1200 * math.log2(k * period / L)
    m["seconds"] = L / rate
    dp = 0.0
    if policy and policy.hi:
        s = L / rate
        if s < policy.lo: dp = min(1, .5 + .5 * (1 - s / policy.lo))
        elif s > policy.hi: dp = min(1, .3 * s / policy.hi)
        else: dp = .5 * policy.longer * (1 - (s - policy.lo) / max(1e-9, policy.hi - policy.lo))
    pen = (WEIGHTS["wave"] * min(1, wave) + WEIGHTS["slope"] * min(1, m["slope"]) +
           WEIGHTS["rms"] * min(1, m["rms_db"] / 6) + WEIGHTS["spectral"] * min(1, m["spectral_db"] / 12) +
           WEIGHTS["duration"] * dp)
    fails = []
    if r0 < 1e-4: fails.append("loop is nearly silent")
    if jump > max(GATES["jump"] * ref, LSB16) and tonal: fails.append("step at the seam")
    if not tonal and m["jump"] > 1.0: fails.append("step at the seam")
    if tonal and m["corr"] is not None and m["corr"] < GATES["corr"]: fails.append("waveform does not line up")
    if m["rms_db"] > (GATES["rms_tonal"] if tonal else GATES["rms_texture"]): fails.append("level changes across the loop")
    if m["cents"] is not None and abs(m["cents"]) > GATES["cents"]: fails.append("loop shifts the pitch")
    if m["spectral_db"] > GATES["spectral"]: fails.append("tone changes across the loop")
    return Loop(int(start), int(end), round(100 * (1 - pen), 1), not fails, metrics=m, failures=fails)


def _usable(m, rate, kind, pol):
    env, hop = envelope(m, rate, 30); pk = env.max()
    on = np.flatnonzero(env > pk * 10 ** (-(45 if kind == "piano" else 30) / 20))
    a, b = int(on[0]) * hop, min(len(m), int(on[-1]) * hop + hop)
    body = env[on[0]:on[-1] + 1]
    if kind not in ("piano", "bass") and len(body) > 20:    # drop a release tail
        sus = np.median(body[int(.3 * len(body)):int(.7 * len(body))])
        ok = np.flatnonzero(env > sus * .7); b = min(b, int(ok[-1]) * hop)
    peak = int(env.argmax()) * hop
    s = a + int(pol.skip * (b - a))
    if kind in ("piano", "bass", "lead") and peak < a + .5 * (b - a): s = max(s, peak + int(.03 * rate))
    return s, b


def find(x, rate, kind: str, f0: float | None, count=3, crossfade_ms=25.0, curve="equal_gain") -> list[Loop]:
    """Best `count` loops, or [] when the sound should stay a one-shot."""
    if x.ndim == 1: x = x[:, None]
    N = len(x); m = mono(x)
    if kind == "drum" or N < 32 or np.abs(m).max() < 1e-5: return []
    tonal = bool(f0) and kind != "noise"; P = rate / f0 if tonal else None
    pol = POLICY[kind]
    if kind == "single_cycle":
        if not tonal: return []
        out = []
        kmax = int(min(8, N // P))
        for k in range(1, kmax + 1):
            for L in {int(math.floor(k * P)), int(math.ceil(k * P))}:
                for s in {0, max(0, N - L), max(0, (N - L) // 2)}:
                    if 4 <= L and s + L <= N: out.append(measure(x, rate, s, s + L, P, True, pol))
        if abs(N - round(N / P) * P) <= 1: out.append(measure(x, rate, 0, N, N / max(1, round(N / P)), True, pol))
        for l in out: l.style = "single_cycle" if l.metrics["cycles"] == 1 else "multi_cycle"
        out.sort(key=lambda l: (-l.passed, -l.score)); return out[:count]
    if N < .1 * rate and not tonal: return []
    us, ue = _usable(m, rate, kind, pol); U = ue - us
    floor = int(4 * P) if tonal else int(.1 * rate)
    if U < floor + 64: return []
    dmin = min(max(int(pol.lo * rate), floor), max(floor, int(.5 * U))); dmax = min(int(pol.hi * rate), U - 32)
    if dmax <= dmin: dmax = min(U - 8, dmin + int(max(P or 0, 64)) + 8)
    W = int(np.clip(2 * P, 64, 4096)) if tonal else 1024
    us = max(us, W)
    if ue - us - dmin < 16: return []
    starts = np.unique(np.linspace(us, max(us, ue - dmin - 8), 28).astype(int))
    r = int(min(P if tonal else 256, 2048)); cand = []; csq = np.concatenate([[0], np.cumsum(m * m)])
    for s in starts:                       # snap to a rising zero crossing
        seg = m[s:s + r + 1]; z = np.flatnonzero((seg[:-1] <= 0) & (seg[1:] > 0))
        if len(z): s = int(s + z[0] + 1)
        e0, e1 = s + dmin, min(s + dmax, ue, N)
        if e1 - e0 < 4: continue
        t = m[s - W:s]; reg = m[e0 - W:e1]
        c = signal.correlate(reg, t, "valid", method="fft")
        en = csq[e0:e1 + 1] - csq[e0 - W:e1 - W + 1]; et = float((t * t).sum())
        d = np.maximum(en + et - 2 * c, 0) / (en + et + 1e-12)
        d = d + .02 * pol.longer * (1 - np.arange(len(d)) / len(d))
        nb = 10; blk = max(1, len(d) // nb)
        for k in range(0, len(d), blk): cand.append((s, e0 + k + int(d[k:k + blk].argmin())))
    res = [measure(x, rate, s, e, P, tonal, pol) for s, e in dict.fromkeys(cand) if e - s >= 4]
    res.sort(key=lambda l: (-l.passed, -l.score))
    if crossfade_ms and not any(l.passed for l in res[:1]):
        extra = []
        for l in res[:12]:
            n = int(min(crossfade_ms / 1000 * rate, l.start, (l.end - l.start) // 4))
            if n < 16: continue
            # only the audio near the loop matters, so blend a short copy
            off = max(0, l.start - max(n, W) - 8)
            y = crossfade_loop(x[off:l.end], l.start - off, l.end - off, n, curve)
            q = measure(y, rate, l.start - off, l.end - off, P, tonal, pol)
            q.start, q.end, q.crossfade, q.style = l.start, l.end, n, "crossfade"
            q.score = round(q.score - 2, 1); extra.append(q)      # prefer an untouched seam
        res = sorted(res + extra, key=lambda l: (-l.passed, -l.score))
    out = []
    for l in res:                          # keep genuinely different choices
        if all(abs(l.start - o.start) + abs(l.end - o.end) > .04 * rate for o in out): out.append(l)
        if len(out) == count: break
    return out
