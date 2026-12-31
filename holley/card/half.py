"""Half rate: store a dark sound at 16 kHz and mark its root an octave higher. Same pitch, half the space, nothing above 7.2 kHz."""
from __future__ import annotations
from functools import lru_cache
import numpy as np
from scipy import signal

RATE = 32000
EDGE, STOP = 7200, 8000            # kept up to EDGE; silent from STOP, so nothing folds back
CLEAR, LIMIT = -60.0, -48.0        # loudest moment above EDGE, compared with the sound's loudest moment, in dB


@lru_cache(maxsize=2)
def _fir(bright):
    """Low-pass that also undoes the extra softening the synth's playback adds to half-rate data.
    That softening follows the stored samples, so at half rate it would start an octave lower."""
    n, beta = signal.kaiserord(90, (STOP - EDGE) / (RATE / 2)); n |= 1; h = signal.firwin(n, (EDGE + STOP) / 2, window=("kaiser", beta), fs=RATE); N = 4096
    f = np.fft.rfftfreq(N, 1 / RATE); G = lambda rate: (10 + 6 * np.cos(2 * np.pi * np.minimum(f, STOP) / rate)) / 16
    H = np.fft.rfft(np.roll(np.pad(h, (0, N - n)), -(n // 2))).real * ((1 if bright else G(RATE)) / G(RATE / 2)); k = n // 2 + 48; k += k % 2
    return np.roll(np.fft.irfft(H, N), k)[:2 * k + 1]


def halve(x, loop, bright=False):
    """One channel at 32 kHz -> (16 kHz data, loop). The loop stays exact: it is moved just past the filter's reach."""
    h = _fir(bool(bright)); k = len(h) // 2
    if not loop: y = signal.fftconvolve(np.pad(x, (k, k)), h, "valid"); return y[::2].copy(), None
    s, e = loop; L = e - s; body = x[s:e]
    if L % 2: L *= 2                                   # an odd loop fits only every second time round
    a = s + k + (s + k) % 2; end = a + L; z = np.concatenate([np.zeros(k), x[:s], np.resize(body, end + k - s)])
    y = signal.fftconvolve(z, h, "valid")[:end:2].copy(); a //= 2; L //= 2; return y, (a, a + L)


def treble(x):
    """How loud the part that would be lost gets, in dB against the loudest moment. Lower is darker."""
    x = np.asarray(x, float); x = x[:, None] if x.ndim == 1 else x; n = 1024
    if len(x) < n: x = np.pad(x, ((0, n - len(x)), (0, 0)))
    hi = signal.sosfiltfilt(signal.butter(8, EDGE, "high", fs=RATE, output="sos"), x, axis=0); m = (len(x) - n) // 256 + 1
    lev = lambda v: np.sqrt(np.lib.stride_tricks.sliding_window_view((v ** 2).mean(1), n)[::256][:m].mean(1)).max()
    return float(20 * np.log10(max(lev(hi), 1e-9) / max(lev(x), 1e-9)))


def verdict(db, root):
    """-> (allowed, words)"""
    if root > 115: return False, "Too high on the keyboard"
    if db <= CLEAR: return True, "Good: no audible loss expected"
    if db <= LIMIT: return True, "Good: very slightly darker"
    return False, "Too bright: keep full rate"
