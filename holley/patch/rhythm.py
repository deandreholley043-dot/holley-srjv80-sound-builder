"""Rhythm Sets: one wave per key from B1 to D7, always played by Part 10. Layout from tables 1-4-1 and 1-4-2 of the
parameter address map (JV-1080 transcription; base addresses, key range and sizes confirmed in the XP-30 manual)."""
from __future__ import annotations
from . import syx
from .params import name_bytes

KEYS, N_COMMON, N_NOTE = range(35, 99), 12, 58
TEMP = (0x02, 0x09)
def user(n):                              # 1 or 2
    if n not in (1, 2): raise ValueError("The synth has USER rhythm sets 1 and 2")
    return (0x10, 0x3F + n)
TOP = [1, 2, 127, 15, 15, 3, 12, 31, 1, 1, 1, 2, 127, 100, 30, 24, 125, 14, *[127] * 4, *[126] * 4, 4, 127, 127, 125, 126, 125, 14, *[127] * 8, 127, 125, 14, *[127] * 7, 127, 63, 127, 3, 127, 127, 127]
# Off by default. No-sustain envelope with long stages: the wave rings to its own end however short the note is.
BLANK = [0, 2, 100, 0, 0, 1, 2, 0, 0, 1, 0, 1, 60, 50, 0, 12, 50, 7, *[0] * 4, *[63] * 4, 0, 127, 0, 50, 63, 50, 7, *[0] * 4, *[127] * 4, 100, 90, 7, 0, 127, 127, 127, 127, 120, 110, 64, 0, 64, 0, 127, 0, 20]
assert len(TOP) == len(BLANK) == N_NOTE


def problems(common, notes):
    out = []
    if len(common) != N_COMMON or any(not 32 <= b <= 127 for b in common): out.append("bad name")
    if set(notes) != set(KEYS): return out + ["missing keys"]
    for k, d in notes.items():
        if len(d) != N_NOTE or any(not 0 <= b <= t for b, t in zip(d, TOP)) or d[0x35] < 1 or (d[3] << 4 | d[4]) > 254: out.append(f"key {k} has a value out of range")
    return out


def from_instrument(ins, use, number):
    """Every key that has a sound plays that sound's own card wave. -> (common, notes, problems)"""
    from ..drums import top_layers
    where = {u["layer"]: n for n, u in enumerate(use) if u["id"] == ins.id}; notes = {k: list(BLANK) for k in KEYS}; bad = []
    for d in notes.values(): d[2] = number
    for i, z in enumerate(top_layers(ins)):
        if z.lo not in notes: continue              # outside B1 to D7; the card check warns about it
        n = where.get(i)
        if n is None: bad.append(f"key {z.lo}: its wave is not on the card"); continue
        d = notes[z.lo]; cents = round(z.tune * 100); semi = round(cents / 100)
        d[0], d[3], d[4], d[7], d[0x0C], d[0x0D], d[0x29], d[0x33], d[0x39] = 1, n >> 4, n & 15, z.mute, 60 + semi, 50 + cents - 100 * semi, z.level, 64 + z.pan, z.reverb
        if ins.bright: d[0x1A], d[0x1B], d[0x1E], d[0x1F] = 1, 90, 63 + 40, 100      # low-pass; full velocity opens it completely. Starting points, to be tuned by ear
    c = name_bytes(ins.card_name or ins.name); return c, notes, bad + problems(c, notes)


def blocks(where): return [((*where, 0, 0), N_COMMON)] + [((*where, k, 0), N_NOTE) for k in KEYS]
def packets(common, notes, where=TEMP, device=17): return [m for (a, _), d in zip(blocks(where), [common, *(notes[k] for k in KEYS)]) for m in syx.packets(a, d, device)]


def read(blob):
    """-> {(address high bytes): (common, notes)} for complete rhythm sets. Raises on damage."""
    mem, i = {}, 0
    while i < len(blob):
        j = blob.find(0xF7, i)
        if blob[i] != 0xF0 or j < 0: raise syx.SyxError("This is not a clean SysEx file")
        hit = syx.parse(blob[i:j + 1]); i = j + 1
        if hit: mem.update({hit[0] + k: b for k, b in enumerate(hit[1])})
    out = {}
    for w in (TEMP, user(1), user(2)):
        d = [[mem.get(syx.linear(a) + k) for k in range(n)] for a, n in blocks(w)]
        if all(None not in v for v in d): out[w] = (d[0], dict(zip(KEYS, d[1:])))
    return out
