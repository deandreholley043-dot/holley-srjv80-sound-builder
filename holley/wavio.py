"""Bounds-checked RIFF/WAVE reading and writing.

Loop positions are frames with an *exclusive* end everywhere in the app; the
inclusive ends used by the 'smpl' chunk and by SFZ are converted at the edges.
"""
from __future__ import annotations
import io, os, struct
from dataclasses import dataclass, field
import numpy as np

MAX_BYTES = 1 << 30
LOOP_TYPES = {0: "forward", 1: "pingpong", 2: "reverse"}


class WavError(ValueError):
    pass


@dataclass
class WavData:
    samples: np.ndarray            # float64, shape (frames, channels)
    rate: int
    bits: int
    fmt: str                       # "pcm" or "float"
    data_bytes: int = 0
    root: int | None = None        # MIDI note from metadata
    cents: float = 0.0             # recording is this many cents above root
    loops: list = field(default_factory=list)   # (start, end_exclusive, style)
    warnings: list = field(default_factory=list)

    @property
    def frames(self): return self.samples.shape[0]
    @property
    def channels(self): return self.samples.shape[1]


def _chunks(buf: bytes, warnings: list):
    pos, n = 12, len(buf)
    while pos + 8 <= n:
        cid, size = buf[pos:pos + 4], struct.unpack_from("<I", buf, pos + 4)[0]
        start = pos + 8
        if start + size > n:
            warnings.append(f"Chunk {cid!r} claims {size} bytes but only {n - start} remain; "
                            "read what is present")
            size = n - start
        yield cid, buf[start:start + size]
        pos = start + size + (size & 1)


def read_wav(src) -> WavData:
    if isinstance(src, (bytes, bytearray)):
        buf = bytes(src)
    else:
        if os.path.getsize(src) > MAX_BYTES:
            raise WavError("File is larger than the 1 GiB import limit")
        with open(src, "rb") as f:
            buf = f.read()
    if len(buf) < 12:
        raise WavError("File is too short to be a WAV")
    if buf[:4] == b"RF64":
        raise WavError("RF64 (over 4 GB) WAV files are not supported")
    if buf[:4] != b"RIFF" or buf[8:12] != b"WAVE":
        raise WavError("Not a RIFF/WAVE file")
    warnings: list = []
    fmt = data = smpl = None
    for cid, body in _chunks(buf, warnings):
        if cid == b"fmt " and fmt is None: fmt = body
        elif cid == b"data" and data is None: data = body
        elif cid == b"smpl" and smpl is None: smpl = body
    if fmt is None or len(fmt) < 16:
        raise WavError("Missing or damaged 'fmt ' chunk")
    if data is None:
        raise WavError("Missing 'data' chunk")
    tag, ch, rate, _br, align, bits = struct.unpack_from("<HHIIHH", fmt)
    if tag == 0xFFFE:
        if len(fmt) < 40: raise WavError("Damaged extensible format chunk")
        tag = struct.unpack_from("<H", fmt, 24)[0]
    if not 1 <= ch <= 32: raise WavError(f"Unsupported channel count {ch}")
    if not 1000 <= rate <= 768000: raise WavError(f"Unsupported sample rate {rate}")
    if tag == 1 and bits in (8, 16, 24, 32): kind = "pcm"
    elif tag == 3 and bits in (32, 64): kind = "float"
    else: raise WavError(f"Unsupported WAV encoding (format {tag}, {bits}-bit)")
    width = bits // 8
    if align != ch * width: raise WavError("Block size does not match channels and bit depth")
    frames = len(data) // align
    if frames == 0: raise WavError("The file contains no audio")
    if len(data) % align: warnings.append("Ignored a partial frame at the end of the audio")
    raw = data[:frames * align]
    if kind == "float":
        x = np.frombuffer(raw, "<f4" if bits == 32 else "<f8").astype(np.float64)
        bad = ~np.isfinite(x)
        if bad.any():
            warnings.append(f"{int(bad.sum())} invalid (NaN/Inf) values replaced with silence")
            x = np.where(bad, 0.0, x)
    elif bits == 8:
        x = (np.frombuffer(raw, np.uint8).astype(np.float64) - 128) / 128
    elif bits == 16:
        x = np.frombuffer(raw, "<i2") / 32768.0
    elif bits == 24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = (v - ((v & 0x800000) << 1)) / 8388608.0
    else:
        x = np.frombuffer(raw, "<i4") / 2147483648.0
    out = WavData(x.reshape(frames, ch), rate, bits, kind, len(raw), warnings=warnings)
    if smpl is not None and len(smpl) >= 36:
        _read_smpl(smpl, out)
    return out


def _read_smpl(b: bytes, w: WavData):
    unity, frac = struct.unpack_from("<II", b, 12)
    nloops = struct.unpack_from("<I", b, 28)[0]
    if unity <= 127:
        cents = frac / 2 ** 32 * 100
        w.root, w.cents = unity, cents
        if cents > 50 and unity < 127:
            w.root, w.cents = unity + 1, cents - 100
    for i in range(min(nloops, (len(b) - 36) // 24)):
        _id, typ, s, e, _f, _pc = struct.unpack_from("<6I", b, 36 + 24 * i)
        if s < e < w.frames:
            w.loops.append((s, e + 1, LOOP_TYPES.get(typ, "forward")))
        else:
            w.warnings.append(f"Ignored an out-of-range loop ({s}-{e})")


def quantize(x: np.ndarray, bits: int):
    """Round to nearest with saturation. Returns (int64 codes, clipped count)."""
    s = 2 ** (bits - 1)
    v = np.rint(np.asarray(x) * s)
    clipped = int(np.count_nonzero((v > s - 1) | (v < -s)))
    return np.clip(v, -s, s - 1).astype(np.int64), clipped


def write_wav(path, samples, rate: int, bits: int = 24, fmt: str = "pcm",
              root: int | None = None, cents: float = 0.0, loops=()) -> int:
    """Write atomically; returns the number of samples that had to be clipped."""
    x = np.asarray(samples, np.float64)
    if x.ndim == 1: x = x[:, None]
    if not np.isfinite(x).all(): raise WavError("Refusing to write NaN/Inf audio")
    frames, ch = x.shape
    clipped = 0
    if fmt == "float":
        bits, data = 32, x.astype("<f4").tobytes()
    else:
        v, clipped = quantize(x, bits)
        if bits == 8: data = (v + 128).astype(np.uint8).tobytes()
        elif bits == 16: data = v.astype("<i2").tobytes()
        elif bits == 24:
            data = v.astype("<i4").reshape(-1, 1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
        elif bits == 32: data = v.astype("<i4").tobytes()
        else: raise WavError(f"Unsupported output bit depth {bits}")
    width = bits // 8
    body = io.BytesIO()

    def chunk(cid, b):
        body.write(cid + struct.pack("<I", len(b)) + b + (b"\0" if len(b) & 1 else b""))

    chunk(b"fmt ", struct.pack("<HHIIHH", 3 if fmt == "float" else 1, ch, rate,
                               rate * ch * width, ch * width, bits))
    chunk(b"data", data)
    if root is not None or loops:
        note, c = (60 if root is None else int(root)), float(cents)
        if c < 0 and note > 0: note, c = note - 1, c + 100
        code = {v: k for k, v in LOOP_TYPES.items()}
        s = struct.pack("<9I", 0, 0, round(1e9 / rate), note,
                        min(2 ** 32 - 1, max(0, round(c / 100 * 2 ** 32))), 0, 0, len(loops), 0)
        for i, (a, b, style) in enumerate(loops):
            if not 0 <= a < b <= frames: raise WavError("Loop lies outside the audio")
            s += struct.pack("<6I", i, code[style], a, b - 1, 0, 0)
        chunk(b"smpl", s)
    payload = body.getvalue()
    tmp = str(path) + ".part"
    try:
        with open(tmp, "wb") as f:
            f.write(b"RIFF" + struct.pack("<I", len(payload) + 4) + b"WAVE" + payload)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    return clipped
