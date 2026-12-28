"""FCE-DPCM encoder: signed 8-bit steps, one 4-bit exponent per 16 frames.

The synth keeps a running total, so a loop only stays in tune with itself when the
steps from loop start to loop end add up to exactly zero. Two rules guarantee that:

1. Every running total is a multiple of its frame's step size, and the last total in a
   frame is also a multiple of the next frame's. Encoding then needs no error feedback.
2. The frames holding the loop's start and end use the same exponent. Factory cards do
   this, and real hardware holds the old exponent across the jump.
"""
from __future__ import annotations
import numpy as np

FRAME = 16
FULL = 65536            # 17-bit signed range


def encode(x, loop=None):
    """x: float samples, +/-1.0 full scale. loop: (start, end) with an INCLUSIVE end.

    -> (steps int8, exponents uint8 per 16 frames, running totals int64)
    """
    t = np.clip(np.asarray(x, np.float64) * FULL, -FULL, FULL - 1); n = len(t)
    if n < 2: raise ValueError("Nothing to encode")
    if loop:
        ls, le = loop
        if not (1 <= ls < le == n - 1): raise ValueError("A loop needs audio before it and must end the sample")
        r = min(le - ls + 1, 320); t = t.copy()          # glide the last 10 ms onto the loop start
        t[le - r + 1:] += (t[ls - 1] - t[le]) * np.arange(1, r + 1) / r
        t = t.clip(-FULL, FULL)
        fs, fe = ls // FRAME, le // FRAME
    F = -(-n // FRAME); pad = F * FRAME; idx = np.arange(n) // FRAME
    d = np.abs(np.diff(t, prepend=0.0)); d = np.concatenate([d, np.zeros(pad - n)]).reshape(F, FRAME).max(1)
    e = np.ceil(np.log2(np.maximum(d, 1) / 127)).clip(0, 15).astype(np.int64)
    last = np.arange(FRAME - 1, n, FRAME)
    for _ in range(200):
        if loop: e[fs] = e[fe] = max(e[fs], e[fe])
        g = (1 << e)[idx]; k = last[last // FRAME + 1 < F]
        g[k] = np.maximum(g[k], 1 << e[k // FRAME + 1])
        v = (np.rint(t / g) * g).astype(np.int64)
        if loop: v[le] = v[ls - 1]
        s = np.diff(v, prepend=0); q = s >> e[idx]
        bad = (q < -128) | (q > 127)
        if not bad.any(): break
        e[np.unique(idx[bad])] += 1
        if e.max() > 15: raise ValueError("Signal cannot be encoded")
    else: raise ValueError("Encoder did not settle")
    if not np.array_equal(q << e[idx], s): raise AssertionError("Encoder produced an inexact step")
    return q.astype(np.int8), e.astype(np.uint8), v
