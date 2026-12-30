"""Non-destructive edit recipe: same original + same recipe = same bytes."""
from __future__ import annotations
from dataclasses import dataclass, asdict, field, fields
from fractions import Fraction
import hashlib, json, math
from functools import lru_cache
import numpy as np
from scipy import signal
from . import DSP_VERSION
from . import fx as rack
from .even import CENTRES, apply as even_out
from .padloop import render_pad
from .pianoloop import render_tail
from .loopstyles import crossfade_loop, bake_forward, ONESHOT, STYLES

RATES = [8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 96000]


@dataclass
class Recipe:
    trim_start: int = 0            # original frames
    trim_end: int = 0              # original frames, 0 = to the end
    channels: str = "keep"         # keep | average | left | right
    remove_dc: bool = False
    gain_db: float = 0.0
    invert: bool = False
    fade_in_ms: float = 0.0
    fade_out_ms: float = 0.0
    rate: int = 0                  # 0 = keep original rate
    # loop markers are frames of the *rendered* audio, end exclusive
    loop_style: str = "oneshot"
    loop_start: int = 0
    loop_end: int = 0
    crossfade_ms: float = 0.0
    crossfade_curve: str = "equal_gain"
    root: int = 60
    cents: float = 0.0             # recording is this many cents above root
    pitched: bool = True
    even_db: float = 0.0           # set by Even out: this note against its neighbours
    even_tone: list = field(default_factory=list)   # dB at even.CENTRES, empty = none
    fx: dict = field(default_factory=dict)          # dry effects rack, see holley.fx; empty = none. Replace it, never change it in place.

    def to_dict(self): return asdict(self)

    @classmethod
    def from_dict(cls, d):
        names = {f.name for f in fields(cls)}; r = cls(**{k: v for k, v in d.items() if k in names})
        if r.loop_style not in STYLES: raise ValueError(f"Unknown loop style {r.loop_style!r}")
        if len(r.even_tone) not in (0, len(CENTRES)) or not all(math.isfinite(v) and abs(v) <= 24 for v in [r.even_db, *r.even_tone]): raise ValueError("Bad evening values")
        r.fx = rack.clean(r.fx); return r

    def key(self, sha: str) -> str:
        d = self.to_dict()
        if not self.tail:
            for k in ("root", "cents", "pitched"): d.pop(k)     # do not alter the audio
        if not self.crossfade_ms:
            for k in ("loop_style", "loop_start", "loop_end", "crossfade_curve"): d.pop(k)
        d["fx"] = rack.sounding(self.fx)
        if self.tail: d["f0"] = self.f0
        return hashlib.sha256(json.dumps([sha, DSP_VERSION, d], sort_keys=True).encode()).hexdigest()

    @property
    def tail(self): return self.loop_style == "piano" and self.looped and self.crossfade_ms > 0 and self.pitched
    @property
    def f0(self): return 440 * 2 ** ((self.root + self.cents / 100 + rack.offset(self.fx) - 69) / 12)      # of the edited audio
    @property
    def looped(self): return self.loop_style not in ONESHOT and self.loop_end - self.loop_start >= 4


@lru_cache(maxsize=16)
def _filter(up: int, down: int):
    """Linear-phase low-pass: flat to 90% of the lower Nyquist, ~100 dB down at Nyquist."""
    top = max(up, down); edge = 1.0 / top; width = .1 * edge
    n, beta = signal.kaiserord(100, width); n |= 1
    return signal.firwin(n, edge - width / 2, window=("kaiser", beta))


def resample(x, src: int, dst: int):
    if src == dst: return x
    fr = Fraction(dst, src)
    return signal.resample_poly(x, fr.numerator, fr.denominator, axis=0,
                                window=_filter(fr.numerator, fr.denominator))


def out_rate(r: Recipe, src: int) -> int: return r.rate or src


def render(x, src: int, r: Recipe, crossfade=True):
    """Original audio -> edited audio (loop style not baked)."""
    end = r.trim_end or len(x)
    if not 0 <= r.trim_start < end <= len(x): raise ValueError("Trim points lie outside the recording")
    y = x[r.trim_start:end]
    if y.shape[1] > 1 and r.channels != "keep":
        y = {"left": y[:, :1], "right": y[:, 1:2]}[r.channels] if r.channels in ("left", "right") \
            else y.mean(axis=1, keepdims=True)
    if r.remove_dc: y = y - y.mean(axis=0)
    if r.gain_db or r.invert: y = y * ((-1 if r.invert else 1) * 10 ** (r.gain_db / 20))
    for ms, head in ((r.fade_in_ms, True), (r.fade_out_ms, False)):
        n = min(len(y), int(ms * src / 1000))
        if n > 1:
            y = y.copy(); ramp = np.linspace(0, 1, n)[:, None]
            if head: y[:n] *= ramp
            else: y[-n:] *= ramp[::-1]
    y = resample(y, src, out_rate(r, src))
    if r.even_db or r.even_tone: y = even_out(y, out_rate(r, src), r.even_db, r.even_tone)
    y = rack.apply(y, out_rate(r, src), r.fx)
    if r.tail: y = render_tail(y, out_rate(r, src), r.loop_start, min(r.loop_end, len(y)), int(r.crossfade_ms / 1000 * out_rate(r, src)), r.f0)
    elif r.loop_style == "pad" and r.looped:
        if r.crossfade_ms: y = render_pad(y, out_rate(r, src), r.loop_start, min(r.loop_end, len(y)), int(r.crossfade_ms / 1000 * out_rate(r, src)))
    elif crossfade and r.crossfade_ms and r.looped and r.loop_style != "piano":
        le = min(r.loop_end, len(y))
        y = crossfade_loop(y, r.loop_start, le, int(r.crossfade_ms / 1000 * out_rate(r, src)), r.crossfade_curve)
    return y


def rendered_frames(r: Recipe, n: int, src: int) -> int:
    m = (r.trim_end or n) - r.trim_start; fr = Fraction(out_rate(r, src), src)
    return rack.frames(r.fx, -(-m * fr.numerator // fr.denominator))


def publish_audio(y, r: Recipe, cut_after_loop=False):
    """Bake non-forward styles so every player hears the same thing -> (audio, loop|None)."""
    if not r.looped:
        return bake_forward(y, r.loop_style if r.loop_style in ONESHOT else "oneshot", 0, 0)
    a, loop = bake_forward(y, r.loop_style, r.loop_start, min(r.loop_end, len(y)))
    if cut_after_loop and r.loop_style != "sustain_release": a = a[:loop[1]]
    return a, loop


def carry_loop(old: Recipe, new: Recipe, n: int, src: int) -> Recipe:
    """Keep loop markers on the same musical spot when trim or rate changes."""
    if (old.trim_start, old.trim_end, old.rate) == (new.trim_start, new.trim_end, new.rate) and rack.frames(old.fx, 1 << 20) == rack.frames(new.fx, 1 << 20): return new
    a, b = out_rate(old, src), out_rate(new, src)
    m = rendered_frames(new, n, src)
    ka, kb = rack.frames(old.fx, 1 << 20) / (1 << 20), rack.frames(new.fx, 1 << 20) / (1 << 20)
    conv = lambda f: int(round((f / ka * src / a + old.trim_start - new.trim_start) * b / src * kb))
    s, e = max(0, conv(new.loop_start)), min(m, conv(new.loop_end))
    if e - s < 4: s, e = 0, 0
    new.loop_start, new.loop_end = s, e
    return new
