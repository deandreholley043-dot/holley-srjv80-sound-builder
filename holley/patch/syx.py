"""Roland DT1 messages for XP-30 patches, and a separate reader that checks them.

One message per block, as the instrument itself sends them: common, then tones 1-4.
"""
from __future__ import annotations
from .params import N_COMMON, N_TONE

MODEL = 0x6A
TEMP = (0x03, 0x00)                       # patch-mode temporary area: heard at once, not stored
def user(n): return (0x11, n)             # n = 0..127 for USER:001..128


def dt1(addr, data, device=17):
    if not 1 <= device <= 32: raise ValueError("Device ID must be 1-32")
    if len(data) > 256 or any(not 0 <= b <= 127 for b in (*addr, *data)): raise ValueError("Not valid 7-bit SysEx data")
    body = bytes(addr) + bytes(data); return bytes([0xF0, 0x41, device - 1, MODEL, 0x12]) + body + bytes([-sum(body) & 0x7F, 0xF7])


def patch_messages(common, tones, where=TEMP, device=17):
    return b"".join([dt1((*where, 0, 0), common, device)] + [dt1((*where, 0x10 + 2 * i, 0), t, device) for i, t in enumerate(tones)])


class SyxError(ValueError): pass


def read(blob: bytes):
    """-> {(area high byte, slot): (common, tones)} for every complete patch. Raises on damage."""
    mem, i, other = {}, 0, 0
    while i < len(blob):
        if blob[i] != 0xF0: raise SyxError(f"Unexpected byte at position {i}: this is not a clean SysEx file")
        j = blob.find(0xF7, i)
        if j < 0: raise SyxError("The last message is cut off")
        m = blob[i:j + 1]; i = j + 1
        if len(m) < 12 or m[1] != 0x41 or m[3] != MODEL or m[4] != 0x12: other += 1; continue
        if max(m[1:-1]) > 127: raise SyxError("A message contains invalid data")
        if sum(m[5:-1]) % 128: raise SyxError("A message has a wrong checksum")
        a = m[5] << 21 | m[6] << 14 | m[7] << 7 | m[8]
        for k, b in enumerate(m[9:-2]): mem[a + k] = b
    out = {}
    for hi, slots in ((0x03, 1), (0x11, 128)):
        for s in range(slots):
            base = hi << 21 | s << 14; blocks = [(base, N_COMMON)] + [(base + ((0x10 + 2 * t) << 7), N_TONE) for t in range(4)]; d = []
            for a, n in blocks:
                v = [mem.get(a + k) for k in range(n)]
                if n == N_COMMON and v[-2:] == [None, None] and None not in v[:-2]: v[-2:] = [0, 0]      # JV-1080 dumps are two bytes shorter
                d.append(v)
            if all(None not in v for v in d): out[hi, s] = (d[0], d[1:])
    if not out: raise SyxError("No complete XP/JV patch was found" + (f" ({other} other messages were skipped)" if other else ""))
    return out
