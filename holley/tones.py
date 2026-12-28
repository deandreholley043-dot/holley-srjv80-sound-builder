"""Original synthetic sounds used by the tests, the self-test and "Add demo sounds"."""
import numpy as np


def saw(f, secs, rate, harm=40, detune=0.0, vib=0.0, vib_hz=5.5):
    t = np.arange(int(secs * rate)) / rate; f = f * 2 ** (detune / 1200)
    ph = 2 * np.pi * f * t
    if vib: ph = ph + f * (vib * np.log(2) / 1200) / vib_hz * np.sin(2 * np.pi * vib_hz * t)
    k = np.arange(1, max(2, min(harm, int(.42 * rate / f))) + 1)
    return sum(np.sin(i * ph + i * i * .3) / i for i in k) * .35


def fade(x, rate, a=.005, r=.05):
    n, m = max(1, int(a * rate)), max(1, int(r * rate)); y = x.copy()
    y[:n] *= np.linspace(0, 1, n); y[-m:] *= np.linspace(1, 0, m); return y


def demo(rate=44100, seed=80):
    """name -> (audio, midi root or None)"""
    rng = np.random.default_rng(seed); t = lambda s: np.arange(int(s * rate)) / rate
    note = lambda m: 440 * 2 ** ((m - 69) / 12)
    out = {}
    pad = sum(saw(note(60), 4, rate, 18, d) for d in (-6, 0, 7)) / 2.4
    out["Demo Pad C4"] = (fade(pad, rate, .5, .6), 60)
    out["Demo Organ C3"] = (fade(sum(np.sin(2 * np.pi * note(48) * h * t(1.5)) * g for h, g in
                            ((1, .4), (2, .3), (3, .2), (4, .15), (8, .08))) * .6, rate, .006, .05), 48)
    e = np.exp(-t(2) * 2.2)
    out["Demo Bass E1"] = (fade(saw(note(28), 2, rate, 30) * e, rate, .003, .05), 28)
    ep = (np.sin(2 * np.pi * note(64) * t(3) + 1.8 * np.exp(-t(3) * 5) * np.sin(2 * np.pi * note(64) * t(3)))
          * np.exp(-t(3) * 1.4) * .6)
    out["Demo Keys E4"] = (fade(ep, rate, .002, .1), 64)
    k = t(.45); out["Demo Kick"] = (np.sin(2 * np.pi * (48 * k + 9 * (1 - np.exp(-k * 28)))) * np.exp(-k * 9) * .9, None)
    s = t(.3); out["Demo Snare"] = ((rng.normal(0, .3, len(s)) * np.exp(-s * 18)
                                   + .4 * np.sin(2 * np.pi * 185 * s) * np.exp(-s * 25)).clip(-.95, .95), None)
    h = t(.12); out["Demo Hat"] = (np.diff(rng.normal(0, .25, len(h) + 1)).clip(-.9, .9) * np.exp(-h * 45), None)
    return out
