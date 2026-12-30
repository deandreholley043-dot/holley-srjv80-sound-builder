"""Loop styles as one index map, shared by live playback and by baking.

Because the audition engine and the forward-loop bake both use frame_map(), a
baked file plays back exactly what was auditioned.
"""
from __future__ import annotations
import numpy as np

# key: (label, what it does)
STYLES = {
    "forward": ("Forward loop", "Repeats start to end. The safest choice for SR-JV80 hardware."),
    "pingpong": ("Ping-pong loop", "Plays forward, then backward. Exported as a baked forward loop."),
    "reverse": ("Reverse loop", "Repeats the loop segment backward. Exported as a baked forward loop."),
    "reverse_pingpong": ("Reverse ping-pong", "Starts backward, then alternates. Exported as a baked forward loop."),
    "single_cycle": ("Single-cycle loop", "Repeats exactly one waveform period."),
    "multi_cycle": ("Multi-cycle loop", "Repeats several periods or a longer texture."),
    "crossfade": ("Crossfade loop", "Forward loop with the tail blended into the head."),
    "piano": ("Piano loop", "Keeps the real strike and early decay, then holds a matched steady tone. An envelope makes it fade."),
    "pad": ("Pad loop", "Keeps the attack and all the movement. Each tone is brought back in step, so the return is not heard."),
    "sustain_release": ("Sustain + release", "Loops while held, then plays the rest of the sample."),
    "oneshot": ("One-shot", "Plays once, no loop."),
    "reverse_oneshot": ("Reverse one-shot", "Plays once, backward. Exported as reversed audio."),
}
FORWARD_LIKE = {"forward", "single_cycle", "multi_cycle", "crossfade", "piano", "pad", "sustain_release"}
ONESHOT = {"oneshot", "reverse_oneshot"}
MIN_LOOP = 4


def frame_map(i, style: str, n: int, ls: int, le: int):
    """Map play-order frame numbers to source frames (-1 = silence/finished)."""
    i = np.asarray(i, np.int64)
    L = le - ls
    if style == "oneshot" or (style not in ONESHOT and L < MIN_LOOP):
        out = np.where(i < n, i, -1)
    elif style == "reverse_oneshot":
        out = np.where(i < n, n - 1 - i, -1)
    elif style in FORWARD_LIKE:
        out = np.where(i < le, i, ls + (i - ls) % L)
    elif style == "pingpong":
        q = (i - ls) % (2 * L - 2)
        out = np.where(i < le, i, np.where(q < L, ls + q, ls + 2 * L - 2 - q))
    elif style == "reverse":
        out = np.where(i < le, i, le - 1 - (i - le) % L)
    elif style == "reverse_pingpong":
        n1 = n - 1 - ls
        q = (i - n1) % (2 * L - 2)
        out = np.where(i <= n1, n - 1 - i, np.where(q < L, ls + q, ls + 2 * L - 2 - q))
    else:
        raise ValueError(f"Unknown loop style {style}")
    return np.where(i < 0, -1, out)


def bake_forward(x, style: str, ls: int, le: int):
    """Return (audio, loop) where loop is None or a plain forward (start, end)."""
    x = np.asarray(x)
    n, L = len(x), le - ls
    if style in FORWARD_LIKE: return x, (ls, le)
    if style == "oneshot": return x, None
    if style == "reverse_oneshot": return x[::-1].copy(), None
    if style == "pingpong": a, b = ls, ls + 2 * L - 2
    elif style == "reverse": a, b = le, le + L
    elif style == "reverse_pingpong": a, b = n - 1 - ls, n - 1 - ls + 2 * L - 2
    else: raise ValueError(f"Unknown loop style {style}")
    return x[frame_map(np.arange(b), style, n, ls, le)], (a, b)


def crossfade_loop(x, ls: int, le: int, n: int, curve: str = "equal_gain"):
    """Blend the audio before the loop start into the loop's tail (on a copy)."""
    n = int(min(n, ls, (le - ls) // 4))
    if n < 2: return x
    t = (np.arange(1, n + 1) / n)[:, None] if x.ndim == 2 else np.arange(1, n + 1) / n
    fin, fout = (np.sin(t * np.pi / 2), np.cos(t * np.pi / 2)) if curve == "equal_power" else (t, 1 - t)
    y = x.copy()
    y[le - n:le] = fout * x[le - n:le] + fin * x[ls - n:ls]
    # past the loop end, glide back to the recording so release tails do not click
    k = min(n, len(x) - le)
    if k >= 2: y[le:le + k] = fout[:k] * x[ls:ls + k] + fin[:k] * x[le:le + k]
    return y
