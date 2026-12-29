"""What each synthesizer supports. A model is editable only when its patch format was confirmed."""
from __future__ import annotations
from dataclasses import dataclass

BUILT = {9: ("Session", 206), 2: ("Orchestral", 174), 11: ("Techno", 255)}


@dataclass(frozen=True)
class Profile:
    key: str; name: str; editable: bool; model: tuple        # SysEx model ID bytes
    common: int = 0                    # bytes in Patch Common
    reply: tuple | None = None         # identity reply: family and number codes
    slots: tuple = (); built_in: tuple = ()
    device: int = 0                    # fixed device ID, 0 = adjustable
    off: tuple = ()                    # parameters this model does not have
    rhythm: bool = False               # its Rhythm Set layout has been confirmed
    note: str = ""; source: str = ""


_SAME = "Same patch format as the XP-30 with small differences. Not tested on hardware."
_OTHER = "This model uses a different patch format, so the editor, SYX export and MIDI sending are switched off for it."
PROFILES = {p.key: p for p in (
    Profile("xp30", "Roland XP-30", True, (0x6A,), 74, (0x6A, 0, 4, 0), ("D", "E"), (9, 2, 11), rhythm=True, note="Main target. Not tested on hardware yet.", source="Roland XP-30 Owner's Manual: MIDI Implementation and Parameter Address Map"),
    Profile("jv2080", "Roland JV-2080", True, (0x6A,), 74, None, tuple("ABCDEFGH"), note=_SAME, source="sigma/integral issue 194, citing Roland's JV-2080 manual"),
    Profile("jv1010", "Roland JV-1010", True, (0x6A,), 74, (0x6A, 0, 5, 0), ("A",), (9, 2, 11), 17, note=_SAME + " Its device ID is fixed at 17.", source="Roland JV-1010 Owner's Manual p. 72-73; sigma/integral issue 194"),
    Profile("xp5080", "Roland XP-50, XP-60 and XP-80", True, (0x6A,), 73, None, tuple("ABCD"), off=("category",), note=_SAME + " No patch category.", source="sigma/integral issue 194, citing Roland's XP-80 manual"),
    Profile("jv1080", "Roland JV-1080", True, (0x6A,), 72, None, tuple("ABCD"), off=("category", "clock"), rhythm=True, note=_SAME + " No patch category or clock source.", source="Roland JV-1080 MIDI implementation, transcribed in hauti123/go-jv-1080"),
    Profile("jv80", "Roland JV-80, JV-880, JV-90 and JV-1000", False, (0x46,), slots=("A",), note=_OTHER, source="Roland JV-90 Owner's Manual (model ID 46H)"),
    Profile("jd990", "Roland JD-990", False, (), slots=("A",), note=_OTHER, source="MIDI implementation not obtained yet"),
    Profile("xv", "Roland XV-88, XV-3080 and XV-5080", False, (0x00, 0x10), reply=(0x10, 1, 0, 0), slots=tuple("AB"), note=_OTHER, source="Roland XV-88, XV-3080 and XV-5080 manuals (model ID 00H 10H)"),
    Profile("fa76", "Roland Fantom FA-76", False, (0x00, 0x10), slots=("A",), note=_OTHER, source="Roland Fantom MIDI Implementation (model ID 00H 10H)"),
)}


def identify(msg):
    """Identity reply -> (list of possible profiles, device ID, text) or None."""
    m = bytes(msg)
    if len(m) != 15 or m[0] != 0xF0 or m[1] != 0x7E or m[3:5] != b"\x06\x02": return None
    if m[5] != 0x41: return [], m[2] + 1, "Not a Roland instrument"
    code = tuple(m[6:10]); hit = [p for p in PROFILES.values() if p.reply == code]
    if hit: return hit, m[2] + 1, hit[0].name
    if code[0] == 0x6A: return [p for p in PROFILES.values() if p.editable and not p.reply], m[2] + 1, "A Roland JV/XP model (choose which one)"
    return [], m[2] + 1, "A Roland instrument this app does not know (" + " ".join(f"{x:02X}" for x in code) + ")"
