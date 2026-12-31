"""Independent SR-JV80 image reader. Must not import encode.py, image.py or build.py."""
from __future__ import annotations
from dataclasses import dataclass, field
import struct
import numpy as np

MODES = {0: "Forward loop", 1: "Ping-pong loop", 2: "One-shot", 4: "Reverse", 5: "Reverse ping-pong", 6: "Reverse one-shot"}


class CardReadError(ValueError): pass


@dataclass
class CardSample:
    volume: int; start: int; loop: int; end: int; mode: int; root: int; fine: int; loop_fine: int
    @property
    def frames(self): return self.end - self.start + 1
    @property
    def pitch(self): return self.root - (self.fine - 1024) / 1024       # MIDI pitch the recording has at 32 kHz


@dataclass
class CardWave:
    name: str
    zones: list                    # [(low key, high key, sample index)]


@dataclass
class Card:
    plain: bytes; card_id: str; date: str; rate: int
    samples: list = field(default_factory=list); waves: list = field(default_factory=list); tables: int = 0
    patches: list = field(default_factory=list)      # [(common 74 bytes, four tones of 129 bytes)] from the JV-1080/XP table
    @property
    def number(self): d = "".join(c for c in self.card_id if c.isdigit()); return int(d) if d else None

    def exponent(self, a): b = self.plain[(a & 0xFFF00000) | ((a & 0xFFFFF) >> 5)]; return b >> 4 if a & 16 else b & 15

    def decode(self, s: CardSample):
        """Running totals (int64, +/-65536 = full scale) from the start to the inclusive end."""
        a = np.arange(s.start, s.end + 1); raw = np.frombuffer(self.plain, np.uint8)
        d = raw[a].astype(np.int64); d[d > 127] -= 256
        e = raw[(a & ~0xFFFFF) + ((a & 0xFFFFF) >> 5)].astype(np.int64); e = np.where(a & 16, e >> 4, e & 15)
        return np.cumsum(d * (1 << e))

    def play_steps(self, s: CardSample, n: int):
        """Step through a forward loop like the chip: one running total, and the end frame's
        exponent stays in use until playback leaves the first 16-sample frame of the loop."""
        L = s.end - s.loop + 1; i = np.arange(n); a = np.where(i < s.frames, s.start + i, s.loop + (i - s.frames) % L)
        raw = np.frombuffer(self.plain, np.uint8); d = raw[a].astype(np.int64); d[d > 127] -= 256
        ea = np.where((i >= s.frames) & ((a >> 4) == (s.loop >> 4)), s.end, a); e = raw[(ea & ~0xFFFFF) + ((ea & 0xFFFFF) >> 5)].astype(np.int64); e = np.where(ea & 16, e >> 4, e & 15)
        return np.cumsum(d << e)

    def lookup(self, wave: int, key: int):
        for lo, hi, s in self.waves[wave].zones:
            if lo <= key <= hi: return s
        return None


def _unscramble(b: bytes) -> bytes:
    # inverse permutation, written as "output bit i comes from input bit T[i]"
    data = (2, 0, 4, 5, 7, 6, 3, 1)
    # note: solved from the published descrambler, bit by bit, not from the writer's table
    out_from = {1: 0, 4: 1, 0: 2, 2: 3, 3: 4, 15: 5, 10: 6, 17: 7, 14: 8, 5: 9, 7: 10, 12: 11, 16: 12, 6: 13, 18: 14, 11: 15, 13: 16, 9: 17, 8: 18}
    s = np.frombuffer(b, np.uint8); n = np.arange(1 << 19); src = np.zeros(1 << 19, np.int64)
    for o, i in out_from.items(): src += (n >> o & 1) << i
    v = np.arange(256); lut = sum((v >> data[i] & 1) << i for i in range(8)).astype(np.uint8)
    return b"".join(lut[s[o:o + (1 << 19)][src]].tobytes() for o in range(0, len(s), 1 << 19))


def read(blob: bytes) -> Card:
    if len(blob) not in (1 << 21, 1 << 22, 1 << 23): raise CardReadError(f"Expected a 2, 4 or 8 MB image, got {len(blob):,} bytes")
    if blob[:12] != b"Roland JV80 ": raise CardReadError("Not a scrambled SR-JV80 image (the 'Roland JV80' marker is missing)")
    p = _unscramble(blob); size = len(p)
    text = lambda a, n: p[a:a + n].split(b"\0")[0].decode("ascii", "replace").strip()
    ns, nw = struct.unpack_from(">HH", p, 0x60); ts, tw = struct.unpack_from(">II", p, 0x80)
    c = Card(p, text(0x20, 16), text(0x30, 10), struct.unpack_from(">H", p, 0x40)[0] * 100, tables=18 * ns + 60 * nw)
    if ts + 18 * ns > size or tw + 60 * nw > size: raise CardReadError("The sample or wave table points outside the image")
    for i in range(ns):
        r = p[ts + 18 * i:ts + 18 * i + 18]; n3 = lambda o: int.from_bytes(r[o:o + 3], "big")
        s = CardSample(r[0], n3(1), n3(4), n3(7), r[12], r[13], int.from_bytes(r[14:16], "big"), int.from_bytes(r[16:18], "big"))
        if not s.start <= s.loop <= s.end < size: raise CardReadError(f"Sample {i + 1} has pointers out of order or outside the image")
        if s.start >> 20 != s.end >> 20: raise CardReadError(f"Sample {i + 1} crosses a 1 MB block")
        if s.start & 0xFFFFF < 0x8000: raise CardReadError(f"Sample {i + 1} overlaps a block header")
        c.samples.append(s)
    for i in range(nw):
        r = p[tw + 60 * i:tw + 60 * i + 60]; ids = struct.unpack(">16H", r[28:60]); lo, z = 0, []
        for hi, s in zip(r[12:28], ids):
            if s != 0xFFFF:
                if s >= ns: raise CardReadError(f"Wave {i + 1} refers to a sample that does not exist")
                if hi >= lo: z.append((lo, hi, s))
            lo = max(lo, hi + 1)
        c.waves.append(CardWave(r[:12].decode("ascii", "replace").rstrip(), z))
    for b in range(size >> 20):                       # the block whose header says JV-1080/XP
        h = b << 20; np_, pt = struct.unpack_from(">H", p, h + 0x66)[0], struct.unpack_from(">I", p, h + 0x8C)[0]
        if p[h + 0x53] == 5 and 0 < np_ <= 256 and pt + 401 * np_ <= size: c.patches = [_unpack(p[pt + 401 * i:pt + 401 * i + 401]) for i in range(np_)]; c.tables += 401 * np_; break
    return c


# bits per SysEx byte, in address order; two-nibble values are stored low nibble first
_WC = "7" * 12 + "6" + "7" * 12 + "2777" + "4747" + "77777" + "2" + "37757" + "44" + "777" + "46" + "111111" + "7" + "44" + "2222" + "1321" + "4242" + "17"
_WT = "12744" + "2124" + "37" + "77777" + "11112" + "57" * 12 + "31737272" * 2 + "775457444" + "7" * 10 + "37477737444" + "7" * 10 + "727437444" + "7" * 10 + "46777" + "2777"


def _unpack(rec):
    bits = np.unpackbits(np.frombuffer(rec, np.uint8), bitorder="little"); pos = 0
    def block(widths, swap):
        nonlocal pos
        order = list(range(len(widths))); order[swap], order[swap + 1] = swap + 1, swap; out = [0] * len(widths)
        for i in order: w = int(widths[i]); out[i] = int((bits[pos:pos + w] << np.arange(w)).sum()); pos += w
        return out
    common = block(_WC, 44); pos += 12; tones = []
    for _ in range(4): tones.append(block(_WT, 3)); pos += 8
    return common, tones


def soften(v, loop):
    nxt = v[loop[0]] if loop else v[-1]; e = np.concatenate([[0.0], v, [nxt]]); return (3 * e[:-2] + 10 * e[1:-1] + 3 * e[2:]) / 16


def playback(card: Card, s: CardSample, synth_tone=True):
    """Audio for auditioning -> (float samples, loop or None). Loop end is exclusive.

    synth_tone applies the high-frequency softening of Roland's playback interpolation. Two
    independent sources agree on it to about 1 dB up to 12 kHz; it is still an approximation.
    """
    v = card.decode(s) / 65536.0; looped = s.mode == 0; ls = s.loop - s.start
    if synth_tone: v = soften(v, (ls,) if looped else None)
    return v, ((ls, len(v)) if looped else None)
