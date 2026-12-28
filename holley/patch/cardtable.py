"""The bit-packed patch record used in the JV-1080/XP patch table of SR-JV80 cards.

Order and widths follow PythonBlue/SRJV `Import2080.py` (GPL-3.0). An independent project (mpc-plugin-xp08)
uses the same record and reports decoding every factory patch it tried. 401 bytes, lowest bit first.
"""
SIZE = 401
_C = [(i, 7) for i in range(12)] + [(12, 6)] + [(i, 7) for i in range(13, 25)] + [(25, 2), (26, 7), (27, 7), (28, 7), (29, 4), (30, 7), (31, 4), (32, 7), (33, 7), (34, 7), (35, 7), (36, 7), (37, 7), (38, 2),
      (39, 3), (40, 7), (41, 7), (42, 5), (43, 7), (45, 4), (44, 4), (46, 7), (47, 7), (48, 7), (49, 4), (50, 6), (51, 1), (52, 1), (53, 1), (54, 1), (55, 1), (56, 1), (57, 7), (58, 4), (59, 4), (60, 2), (61, 2), (62, 2), (63, 2),
      (64, 1), (65, 3), (66, 2), (67, 1), (68, 4), (69, 2), (70, 4), (71, 2), (72, 1), (73, 7)]
_LFO = [3, 1, 7, 3, 7, 2, 7, 2]
_T = [(0, 1), (1, 2), (2, 7), (4, 4), (3, 4), (5, 2), (6, 1), (7, 2), (8, 4), (9, 3), (10, 7), (11, 7), (12, 7), (13, 7), (14, 7), (15, 7), (16, 1), (17, 1), (18, 1), (19, 1), (20, 2)]
_T += [(21 + i, 7 if i & 1 else 5) for i in range(24)] + [(45 + i, _LFO[i % 8]) for i in range(16)]
_T += list(zip(range(0x3D, 0x46), (7, 7, 5, 4, 5, 7, 4, 4, 4))) + [(i, 7) for i in range(0x46, 0x50)] + list(zip(range(0x50, 0x5B), (3, 7, 4, 7, 7, 7, 3, 7, 4, 4, 4))) + [(i, 7) for i in range(0x5B, 0x65)]
_T += list(zip(range(0x65, 0x6E), (7, 2, 7, 4, 3, 7, 4, 4, 4))) + [(i, 7) for i in range(0x6E, 0x78)] + [(0x78, 4), (0x79, 6), (0x7A, 7), (0x7B, 7), (0x7C, 7), (0x7D, 2), (0x7E, 7), (0x7F, 7), (0x80, 7)]


def pack(common, tones) -> bytes:
    n = pos = 0
    def put(v, bits):
        nonlocal n, pos
        if not 0 <= v < 1 << bits: raise ValueError(f"Value {v} does not fit in {bits} bits")
        n |= v << pos; pos += bits
    for a, b in _C: put(common[a], b)
    pos += 12
    for t in tones:
        for a, b in _T: put(t[a], b)
        pos += 8
    if pos != SIZE * 8: raise AssertionError(f"Record is {pos} bits")
    return n.to_bytes(SIZE, "little")
