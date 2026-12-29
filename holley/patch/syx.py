"""Roland DT1/RQ1 messages for JV/XP patches, and a separate reader that checks them.

Roland's XP-30 manual: data over 128 bytes is split into packets of 128 or fewer, at least 20 ms apart.
"""
from __future__ import annotations
from .params import N_COMMON, N_TONE

MODEL, PACKET = 0x6A, 128
TEMP = (0x03, 0x00)                       # patch-mode temporary area: heard at once, not stored
IDENTITY = bytes([0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7])
def user(n):                              # n = 0..127 for USER:001..128
    if not 0 <= n <= 127: raise ValueError("USER patches are 1-128")
    return (0x11, n)
def linear(a): return a[0] << 21 | a[1] << 14 | a[2] << 7 | a[3]
def address(n): return (n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127)
def blocks(where, common=N_COMMON):       # -> [(address, size)] for common and tones 1-4
    return [((*where, 0, 0), common)] + [((*where, 0x10 + 2 * i, 0), N_TONE) for i in range(4)]


def _message(command, addr, data, device):
    if not 1 <= device <= 32: raise ValueError("Device ID must be 1-32")
    if len(addr) != 4 or any(not 0 <= b <= 127 for b in (*addr, *data)): raise ValueError("Not valid 7-bit SysEx data")
    body = bytes(addr) + bytes(data); return bytes([0xF0, 0x41, device - 1, MODEL, command]) + body + bytes([-sum(body) & 0x7F, 0xF7])


def dt1(addr, data, device=17):
    if not 1 <= len(data) <= PACKET: raise ValueError("A data message holds 1-128 bytes")
    return _message(0x12, addr, data, device)
def rq1(addr, size, device=17): return _message(0x11, addr, address(size), device)
def packets(addr, data, device=17):
    a = linear(addr); return [dt1(address(a + i), data[i:i + PACKET], device) for i in range(0, len(data), PACKET)]
def patch_packets(common, tones, where=TEMP, device=17, common_size=N_COMMON):
    return [m for (a, n), d in zip(blocks(where, common_size), [common, *tones]) for m in packets(a, d[:n], device)]
def patch_messages(common, tones, where=TEMP, device=17, common_size=N_COMMON): return b"".join(patch_packets(common, tones, where, device, common_size))


class SyxError(ValueError): pass


def parse(m, device=None):
    """One DT1 for this model -> (linear address, data); None if it is some other message. Raises if damaged."""
    m = bytes(m)
    if len(m) < 5 or m[0] != 0xF0 or m[1] != 0x41 or m[3] != MODEL or m[4] != 0x12 or (device and m[2] != device - 1): return None
    if len(m) < 12 or m[-1] != 0xF7: raise SyxError("A message is cut off")
    if max(m[1:-1]) > 127: raise SyxError("A message contains invalid data")
    if sum(m[5:-1]) % 128: raise SyxError("A message has a wrong checksum")
    return linear(m[5:9]), m[9:-2]


def read(blob: bytes):
    """-> {(area high byte, slot): (common, tones)} for every complete patch. Raises on damage."""
    mem, i, other = {}, 0, 0
    while i < len(blob):
        if blob[i] != 0xF0: raise SyxError(f"Unexpected byte at position {i}: this is not a clean SysEx file")
        j = blob.find(0xF7, i)
        if j < 0: raise SyxError("The last message is cut off")
        hit = parse(blob[i:j + 1]); i = j + 1
        if not hit: other += 1; continue
        for k, b in enumerate(hit[1]): mem[hit[0] + k] = b
    out = {}
    for hi, slots in ((0x03, 1), (0x11, 128)):
        for s in range(slots):
            d = [[mem.get(linear(a) + k) for k in range(n)] for a, n in blocks((hi, s))]; c = d[0]
            # JV-1080 dumps have 72 common bytes and XP-50/60/80 dumps 73; the missing ones are clock source and category
            while None not in c[:72] and None in c: c[c.index(None)] = 0
            if all(None not in v for v in d): out[hi, s] = (c, d[1:])
    if not out: raise SyxError("No complete XP/JV patch was found" + (f" ({other} other messages were skipped)" if other else ""))
    return out
