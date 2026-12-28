"""Lay encoded samples out in an 8 MiB SR-JV80 image and scramble it.

Header constants, table layouts and the scrambling permutation come from PythonBlue/SRJV
(GPL-3.0), commit 8aba263, with scrambling credited there to hackyourlife.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np

BLOCK, BLOCKS, HEAD = 1 << 20, 8, 1 << 15
SIZE, PAYLOAD = BLOCK * BLOCKS, BLOCK - HEAD          # 992 KiB of steps per block
MAX_WAVES, MAX_ZONES, NAME, EMPTY = 255, 16, 12, 0xFFFF
_ID = bytes.fromhex("a4e9eb29a5e34c1ca6a5a44c8e2f8cae69082ae00ca608594b0ce04b082da20e")
_NEXT = [0x10, 0x20] + [0x08] * 6
_MODEL = {0: 0x02, 1: 0x03, 2: 0x05}                  # JV-80, JD-990 and JV-1080/XP headers
_DATA = [2, 0, 4, 5, 7, 6, 3, 1]                      # data bit i moves to bit _DATA[i]
_ADDR = [2, 0, 3, 4, 1, 9, 13, 10, 18, 17, 6, 15, 11, 16, 8, 5, 12, 7, 14]


@dataclass
class Sample:
    steps: np.ndarray
    exps: np.ndarray
    loop: tuple | None             # inclusive (start, end) or None
    root: int
    fine: int                      # 1024 = in tune, units of 1/1024 semitone
    address: int = -1
    @property
    def size(self): return -(-len(self.steps) // 32) * 32


@dataclass
class Wave:
    name: str
    zones: list = field(default_factory=list)          # [(high key, sample index)]


PATCH, MAX_PATCHES = 401, 256


def table_bytes(n_samples, n_waves, n_patches=0): return 18 * n_samples + 60 * n_waves + PATCH * n_patches


def allocate(sizes, n_samples, n_waves, n_patches=0):
    """Largest-first into the fullest block that still fits. -> (addresses, free bytes per block)

    Addresses are None for anything that does not fit.
    """
    free = [PAYLOAD] * BLOCKS; free[-1] -= -(-table_bytes(n_samples, n_waves, n_patches) // 32) * 32
    pos = [b * BLOCK + HEAD for b in range(BLOCKS)]; out = [None] * len(sizes)
    for i in sorted(range(len(sizes)), key=lambda i: (-sizes[i], i)):
        fit = [b for b in range(BLOCKS) if free[b] >= sizes[i]]
        if not fit: continue
        b = min(fit, key=lambda b: (free[b], b)); out[i] = pos[b]; pos[b] += sizes[i]; free[b] -= sizes[i]
    return out, free


def assemble(samples: list[Sample], waves: list[Wave], date: str, number=100, patches=()) -> bytes:
    """Plain (unscrambled) image. Samples must already have addresses."""
    im = np.full(SIZE, 255, np.uint8)
    def put(a, b): im[a:a + len(b)] = np.frombuffer(bytes(b), np.uint8)
    be = lambda v, n: int(v).to_bytes(n, "big")
    st = SIZE - 18 * len(samples); wt = st - 60 * len(waves); pt = wt - PATCH * len(patches)
    for b in range(BLOCKS):
        o = b * BLOCK; h = bytearray(192); h[0:32] = _ID; h[32:48] = (b"CUS%02d" % number).ljust(16, b"\0")
        h[48:58] = date.encode("ascii"); h[58:64] = b"\xff" * 6; h[0x40:0x42] = be(320, 2); h[0x44] = _NEXT[b]     # 320 = 32 kHz
        if b == 0: h[0x50:0x52] = b"\2\1"; h[0x60:0x62] = be(len(samples), 2); h[0x62:0x64] = be(len(waves), 2); h[0x80:0x84] = be(st, 4)
        elif b in (1, 2): h[0x80:0x84] = be(wt, 4)
        h[0x53] = _MODEL.get(b, 0)
        if b < 3: h[0x84:0x88] = be(wt, 4); h[0x8C:0x90] = h[0x90:0x94] = be(wt, 4)      # no patches or kits: empty tables
        if b == 2 and patches: h[0x66:0x68] = be(len(patches), 2); h[0x8C:0x90] = h[0x90:0x94] = be(pt, 4)      # JV-1080/XP patch table
        put(o, h); put(o + 0xFD, bytes([b, 0, b]))
    for i, s in enumerate(samples):
        a = s.address; n = len(s.steps); put(a, s.steps.tobytes().ljust(s.size, b"\0"))
        e = np.zeros(s.size // 16, np.uint8); e[:len(s.exps)] = s.exps
        x = (a & ~(BLOCK - 1)) + ((a & (BLOCK - 1)) >> 5); im[x:x + len(e) // 2] = e[0::2] | (e[1::2] << 4)
        l0, l1 = s.loop or (n - 2, n - 1)
        put(st + 18 * i, bytes([127]) + be(a, 3) + be(a + l0, 3) + be(a + l1, 3) + b"\0\0" + bytes([0 if s.loop else 2, s.root]) + be(s.fine, 2) + be(1024, 2))
    for i, w in enumerate(waves):
        z = list(w.zones) + [(127, EMPTY)] * (MAX_ZONES - len(w.zones))
        put(wt + 60 * i, w.name.encode("ascii").ljust(NAME) + bytes(k for k, _ in z) + b"".join(be(s, 2) for _, s in z))
    for i, r in enumerate(patches): put(pt + PATCH * i, r)
    return im.tobytes()


def scramble(plain: bytes) -> bytes:
    src = np.frombuffer(plain, np.uint8); lut = np.zeros(256, np.uint8); v = np.arange(256)
    for i, j in enumerate(_DATA): lut |= (((v >> i) & 1) << j).astype(np.uint8)
    a = np.arange(1 << 19); to = np.zeros(1 << 19, np.int64)
    for i, j in enumerate(_ADDR): to |= ((a >> i) & 1) << j
    out = np.empty_like(src)
    for o in range(0, len(src), 1 << 19): out[o + to] = lut[src[o:o + (1 << 19)]]
    return out.tobytes()
