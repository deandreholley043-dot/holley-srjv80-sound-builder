"""Combine two sounds into one new WAV. This is sample layering: it is printed into the audio and is
separate from the synthesizer's four tones, which stay independent in a patch."""
from __future__ import annotations
from dataclasses import dataclass, asdict, field, fields
import numpy as np
from scipy import signal
from .loopstyles import frame_map, ONESHOT
from .recipe import out_rate, resample

MAX_SECONDS = 60


@dataclass
class Side:
    asset: str = ""
    gain_db: float = 0.0
    semitones: float = 0.0
    delay_ms: float = 0.0
    fade_in_ms: float = 0.0
    fade_out_ms: float = 0.0
    invert: bool = False
    sustain: bool = True           # keep a looped sound going to the full length


@dataclass
class Layer:
    a: Side = field(default_factory=Side)
    b: Side = field(default_factory=Side)
    mode: str = "mix"              # mix | crossfade (A turns into B)
    balance: float = 50.0          # mix: 0 = only A, 100 = only B
    xf_start_ms: float = 300.0
    xf_ms: float = 700.0
    seconds: float = 0.0           # 0 = as long as the longer sound
    rate: int = 32000
    normalize: bool = True         # lower or raise the peak to -1 dB

    def to_dict(self): return asdict(self)
    @classmethod
    def from_dict(cls, d):
        side = lambda x: Side(**{k: v for k, v in x.items() if k in {f.name for f in fields(Side)}})
        return cls(side(d["a"]), side(d["b"]), **{k: v for k, v in d.items() if k in {f.name for f in fields(cls)} - {"a", "b"}})


def _shift(x, semis):
    """Resample to change pitch (length changes too, as on a sampler)."""
    if not semis: return x
    n = len(x); m = max(2, int(round(n / 2 ** (semis / 12)))); pad = min(2048, n); k = max(1, int(round(pad * m / n)))
    y = signal.resample(np.concatenate([np.zeros((pad, 1)), x, np.zeros((pad, 1))]), m + 2 * k, axis=0); return y[k:k + m]


def _side(p, s: Side, rate, frames):
    a = p.assets[s.asset]; r = a.recipe; y = p.processed(a).mean(axis=1, keepdims=True); src = out_rate(r, a.rate); need = None
    if s.sustain and r.looped and frames:
        need = int(np.ceil(frames * src / rate * 2 ** (s.semitones / 12))) + 64
        if need > len(y) or r.loop_style not in ONESHOT: y = np.vstack([y, np.zeros((1, 1))])[frame_map(np.arange(need), r.loop_style if r.loop_style != "sustain_release" else "forward", len(y), r.loop_start, r.loop_end)]
    y = _shift(resample(y, src, rate), s.semitones)[:, 0]; y = y[:frames] if need else y
    for ms, tail in ((s.fade_in_ms, False), (s.fade_out_ms, True)):
        n = min(len(y), int(ms * rate / 1000))
        if n > 1: y = y.copy(); ramp = np.linspace(0, 1, n); y[-n:] *= ramp[::-1] if tail else 1; y[:n] *= 1 if tail else ramp
    return np.concatenate([np.zeros(int(s.delay_ms * rate / 1000)), y * ((-1 if s.invert else 1) * 10 ** (s.gain_db / 20))])


def natural_frames(p, l: Layer):
    out = 0
    for s in (l.a, l.b):
        if s.asset in p.assets: a = p.assets[s.asset]; n = len(p.processed(a)) / out_rate(a.recipe, a.rate) / 2 ** (s.semitones / 12) + s.delay_ms / 1000; out = max(out, int(np.ceil(n * l.rate)))
    return out


def render_layer(p, l: Layer, only=None):
    """-> mono float (frames, 1). only: "a" or "b" to hear one side at its own level."""
    if l.a.asset not in p.assets or l.b.asset not in p.assets: raise ValueError("Choose a sound for Wave A and for Wave B")
    n = int(l.seconds * l.rate) or natural_frames(p, l)
    if n > MAX_SECONDS * l.rate: raise ValueError(f"The result would be longer than {MAX_SECONDS} seconds")
    A, B = (np.pad(x, (0, max(0, n - len(x))))[:n] for x in (_side(p, l.a, l.rate, n), _side(p, l.b, l.rate, n)))
    if only: return (A if only == "a" else B)[:, None]
    if l.mode == "crossfade": t = np.clip((np.arange(n) / l.rate * 1000 - l.xf_start_ms) / max(l.xf_ms, .01), 0, 1); y = A * np.cos(t * np.pi / 2) + B * np.sin(t * np.pi / 2)
    else: t = l.balance / 100; y = A * min(1, 2 - 2 * t) + B * min(1, 2 * t)
    pk = np.abs(y).max()
    if pk < 1e-6: raise ValueError("The result is silent. Check the levels, or whether the two sounds cancel.")
    return (y * (10 ** (-1 / 20) / pk) if l.normalize else y)[:, None]


def create(p, l: Layer, name, folder):
    """Render, write a 24-bit WAV and bring it into the project as a new original. The sources are untouched."""
    from pathlib import Path
    from .wavio import write_wav
    y = render_layer(p, l); A, B = p.assets[l.a.asset], p.assets[l.b.asset]; f = Path(folder) / "layer.wav"
    s, r = (l.a, A.recipe) if A.recipe.pitched else (l.b, B.recipe); mid = r.root + r.cents / 100 + s.semitones; root = int(np.clip(round(mid), 0, 127)); tuned = r.pitched
    clipped = write_wav(f, y, l.rate, 24, root=root if tuned else None, cents=(mid - root) * 100 if tuned else 0)
    a = p.import_wav(f, name, rights="; ".join(dict.fromkeys(x.rights for x in (A, B) if x.rights))); a.source_path = ""; a.layer = l.to_dict()
    if not tuned: a.recipe.pitched = False
    return a, clipped
