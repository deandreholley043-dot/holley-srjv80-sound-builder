"""XP-30 patch parameters, from the Parameter Address Map in Roland's XP-30 Owner's Manual
(Patch Common 1-3-1, Patch Tone 1-3-2). Values are the raw 7-bit SysEx data.
"""
from __future__ import annotations
from dataclasses import dataclass
from ..analysis import note_name
from . import efx

N_COMMON, N_TONE = 74, 129
KF = "-100 -70 -50 -30 -10 0 +10 +20 +30 +40 +50 +70 +100 +120 +150 +200".split()
KT = "-100 -70 -50 -40 -30 -20 -10 0 +10 +20 +30 +40 +50 +70 +100".split()
DEST = ["Off", "Pitch", "Cutoff", "Resonance", "Level", "Pan", "Mix", "Chorus", "Reverb", "Pitch LFO1", "Pitch LFO2", "Filter LFO1", "Filter LFO2", "Amp LFO1", "Amp LFO2", "Pan LFO1", "Pan LFO2", "LFO1 rate", "LFO2 rate"]
SRC = ["Off", "Sys ctrl 1", "Sys ctrl 2", "Modulation", "Breath", "Foot", "Volume", "Pan", "Expression", "Pitch bend", "Aftertouch", "LFO1", "LFO2", "Velocity", "Keyfollow", "Playmate"]
DAMP = [f"{h} Hz" for h in (200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000)] + ["Bypass"]
RND = [str(x) for x in (*range(0, 11), *range(20, 101, 10), *range(200, 1201, 100))]
ONOFF, HP = ["Off", "On"], ["Off", "Hold", "Peak"]


@dataclass(frozen=True)
class P:
    at: int; key: str; label: str; lo: int; hi: int; default: int; group: str
    words: tuple | None = None; offset: int = 0; scale: int = 1; two: bool = False; note: bool = False
    def text(self, v):
        if self.note: return note_name(v)
        if self.words: return self.words[v - self.lo]
        x = (v + self.offset) * self.scale; return f"{x:+d}" if self.offset < 0 and x else str(x)


def _p(at, key, label, hi, d, g, words=None, lo=0, **k): return P(at, key, label, lo, len(words) - 1 if words else hi, d, g, tuple(words) if words else None, **k)
S63 = dict(offset=-63); VS = dict(offset=-50, scale=2)

COMMON = [
    _p(0x2E, "level", "Patch level", 127, 110, "Patch"), _p(0x2F, "pan", "Patch pan", 127, 64, "Patch", offset=-64), _p(0x2C, "tempo", "Tempo", 250, 120, "Patch", lo=20, two=True),
    _p(0x31, "bend_up", "Bend up", 12, 2, "Patch"), _p(0x32, "bend_down", "Bend down", 48, 2, "Patch"), _p(0x41, "octave", "Octave shift", 6, 3, "Patch", offset=-3), _p(0x30, "analog", "Analog feel", 127, 0, "Patch"),
    _p(0x33, "assign", "Key assign", 0, 0, "Patch", ["Poly", "Solo"]), _p(0x34, "legato", "Solo legato", 0, 0, "Patch", ONOFF), _p(0x35, "porta", "Portamento", 0, 0, "Patch", ONOFF),
    _p(0x36, "porta_mode", "Portamento mode", 0, 0, "Patch", ["Normal", "Legato"]), _p(0x37, "porta_type", "Portamento type", 0, 0, "Patch", ["Rate", "Time"]), _p(0x38, "porta_start", "Portamento start", 0, 0, "Patch", ["Pitch", "Note"]), _p(0x39, "porta_time", "Portamento time", 127, 20, "Patch"),
    _p(0x40, "vel_switch", "Use velocity ranges", 0, 1, "Patch", ONOFF), _p(0x42, "stretch", "Stretch tune", 0, 0, "Patch", ["Off", "1", "2", "3"]), _p(0x43, "priority", "Voice priority", 0, 0, "Patch", ["Last", "Loudest"]),
    _p(0x44, "struct12", "Structure 1+2", 9, 0, "Patch", offset=1), _p(0x45, "boost12", "Booster 1+2", 0, 0, "Patch", ["0 dB", "+6 dB", "+12 dB", "+18 dB"]), _p(0x46, "struct34", "Structure 3+4", 9, 0, "Patch", offset=1), _p(0x47, "boost34", "Booster 3+4", 0, 0, "Patch", ["0 dB", "+6 dB", "+12 dB", "+18 dB"]),
    _p(0x48, "clock", "Clock source", 0, 0, "Patch", ["Patch", "System"]), _p(0x49, "category", "Category number", 38, 0, "Patch"),
    _p(0x3A, "src2", "Control source 2", 0, 10, "Patch", SRC), _p(0x3B, "src3", "Control source 3", 0, 0, "Patch", SRC), _p(0x3D, "hold1", "Control 1 hold/peak", 0, 0, "Patch", HP), _p(0x3E, "hold2", "Control 2 hold/peak", 0, 0, "Patch", HP), _p(0x3F, "hold3", "Control 3 hold/peak", 0, 0, "Patch", HP),
    _p(0x0C, "efx_type", "Effect type", 0, 0, "Effects", efx.NAMES), _p(0x19, "efx_out", "Effect output", 0, 0, "Effects", ["Mix", "Direct 1", "Direct 2"]), _p(0x1A, "efx_level", "Effect mix level", 127, 127, "Effects"), _p(0x1B, "efx_cho", "Effect to chorus", 127, 0, "Effects"), _p(0x1C, "efx_rev", "Effect to reverb", 127, 0, "Effects"),
    _p(0x1D, "efx_src1", "Effect control 1", 0, 0, "Effects", SRC[:11]), _p(0x1E, "efx_dep1", "Control 1 depth", 126, 63, "Effects", **S63), _p(0x1F, "efx_src2", "Effect control 2", 0, 0, "Effects", SRC[:11]), _p(0x20, "efx_dep2", "Control 2 depth", 126, 63, "Effects", **S63), _p(0x3C, "efx_hold", "Effect hold/peak", 0, 0, "Effects", HP),
    _p(0x21, "cho_level", "Chorus level", 127, 100, "Effects"), _p(0x22, "cho_rate", "Chorus rate", 127, 20, "Effects"), _p(0x23, "cho_depth", "Chorus depth", 127, 40, "Effects"), _p(0x24, "cho_pre", "Chorus pre-delay", 127, 20, "Effects"), _p(0x25, "cho_fb", "Chorus feedback", 127, 0, "Effects"), _p(0x26, "cho_out", "Chorus output", 0, 0, "Effects", ["Mix", "Reverb", "Mix + reverb"]),
    _p(0x27, "rev_type", "Reverb type", 0, 4, "Effects", ["Room 1", "Room 2", "Stage 1", "Stage 2", "Hall 1", "Hall 2", "Delay", "Pan delay"]), _p(0x28, "rev_level", "Reverb level", 127, 90, "Effects"), _p(0x29, "rev_time", "Reverb time", 127, 70, "Effects"), _p(0x2A, "rev_damp", "Reverb HF damp", 0, 14, "Effects", DAMP), _p(0x2B, "rev_fb", "Delay feedback", 127, 0, "Effects"),
]


def _lfo(b, n):
    g = "LFO"; L = f"LFO{n} "; k = f"lfo{n}_"
    return [_p(b, k + "wave", L + "wave", 0, 0, g, ["Triangle", "Sine", "Saw", "Square", "Trapezoid", "S&H", "Random", "Chaos"]), _p(b + 1, k + "sync", L + "key sync", 0, 1, g, ONOFF), _p(b + 2, k + "rate", L + "rate", 127, 88 if n == 1 else 40, g),
            _p(b + 3, k + "offset", L + "offset", 0, 2, g, ["-100", "-50", "0", "+50", "+100"]), _p(b + 4, k + "delay", L + "delay", 127, 0, g), _p(b + 5, k + "fade", L + "fade mode", 0, 0, g, ["Key-on in", "Key-on out", "Key-off in", "Key-off out"]), _p(b + 6, k + "time", L + "fade time", 127, 0, g), _p(b + 7, k + "ext", L + "external sync", 0, 0, g, ["Off", "Clock", "Tap"]),
            _p(0x4D + n, k + "pitch", L + "to pitch", 126, 63, g, **S63), _p(0x62 + n, k + "filter", L + "to filter", 126, 63, g, **S63), _p(0x74 + n, k + "amp", L + "to level", 126, 63, g, **S63), _p(0x7A + n, k + "pan", L + "to pan", 126, 63, g, **S63)]


TONE = [
    _p(0x00, "on", "Tone", 0, 0, "Wave", ONOFF), _p(0x01, "group", "Wave group", 0, 2, "Wave", ["Internal", "PCM card", "Expansion"]), _p(0x02, "group_id", "Board number", 127, 100, "Wave"), _p(0x03, "wave", "Wave number", 254, 0, "Wave", offset=1, two=True), _p(0x05, "gain", "Wave gain", 0, 1, "Wave", ["-6 dB", "0 dB", "+6 dB", "+12 dB"]),
    _p(0x0C, "vel_lo", "Low velocity", 127, 1, "Wave", lo=1), _p(0x0D, "vel_hi", "High velocity", 127, 127, "Wave", lo=1), _p(0x0B, "vel_fade", "Velocity crossfade", 127, 0, "Wave"), _p(0x0E, "key_lo", "Low key", 127, 0, "Wave", note=True), _p(0x0F, "key_hi", "High key", 127, 127, "Wave", note=True),
    _p(0x09, "delay_mode", "Tone delay mode", 0, 0, "Wave", ["Normal", "Hold", "Playmate", "Clock sync", "Tap sync", "Key-off normal", "Key-off decay", "Tempo sync"]), _p(0x0A, "delay_time", "Tone delay time", 127, 0, "Wave"), _p(0x06, "fxm", "FXM", 0, 0, "Wave", ONOFF), _p(0x07, "fxm_color", "FXM color", 3, 0, "Wave", offset=1), _p(0x08, "fxm_depth", "FXM depth", 15, 0, "Wave", offset=1),
    _p(0x3D, "coarse", "Coarse tune", 96, 48, "Pitch", offset=-48), _p(0x3E, "fine", "Fine tune (cents)", 100, 50, "Pitch", offset=-50), _p(0x3F, "random", "Random pitch (cents)", 0, 0, "Pitch", RND), _p(0x40, "pitch_kf", "Pitch keyfollow", 0, 12, "Pitch", KF), _p(0x41, "penv_depth", "Envelope depth", 24, 12, "Pitch", offset=-12), _p(0x42, "penv_vel", "Envelope velocity %", 125, 50, "Pitch", **VS),
    _p(0x43, "penv_v1", "Velocity to time 1", 0, 7, "Pitch", KT), _p(0x44, "penv_v4", "Velocity to time 4", 0, 7, "Pitch", KT), _p(0x45, "penv_kf", "Time keyfollow", 0, 7, "Pitch", KT), *[_p(0x46 + i, f"penv_t{i + 1}", f"Time {i + 1}", 127, 0, "Pitch") for i in range(4)], *[_p(0x4A + i, f"penv_l{i + 1}", f"Level {i + 1}", 126, 63, "Pitch", **S63) for i in range(4)],
    _p(0x50, "filter", "Filter type", 0, 1, "Filter (TVF)", ["Off", "Low-pass", "Band-pass", "High-pass", "Peaking"]), _p(0x51, "cutoff", "Cutoff", 127, 127, "Filter (TVF)"), _p(0x53, "reso", "Resonance", 127, 0, "Filter (TVF)"), _p(0x52, "cutoff_kf", "Cutoff keyfollow", 0, 5, "Filter (TVF)", KF), _p(0x54, "reso_vel", "Resonance velocity %", 125, 50, "Filter (TVF)", **VS), _p(0x55, "fenv_depth", "Envelope depth", 126, 63, "Filter (TVF)", **S63),
    _p(0x56, "fenv_curve", "Velocity curve", 6, 0, "Filter (TVF)", offset=1), _p(0x57, "fenv_vel", "Envelope velocity %", 125, 50, "Filter (TVF)", **VS), _p(0x58, "fenv_v1", "Velocity to time 1", 0, 7, "Filter (TVF)", KT), _p(0x59, "fenv_v4", "Velocity to time 4", 0, 7, "Filter (TVF)", KT), _p(0x5A, "fenv_kf", "Time keyfollow", 0, 7, "Filter (TVF)", KT),
    *[_p(0x5B + i, f"fenv_t{i + 1}", f"Time {i + 1}", 127, (0, 40, 40, 30)[i], "Filter (TVF)") for i in range(4)], *[_p(0x5F + i, f"fenv_l{i + 1}", f"Level {i + 1}", 127, (127, 100, 80, 0)[i], "Filter (TVF)") for i in range(4)],
    _p(0x65, "tone_level", "Tone level", 127, 110, "Level (TVA)"), _p(0x77, "tone_pan", "Tone pan", 127, 64, "Level (TVA)", offset=-64), _p(0x69, "aenv_curve", "Velocity curve", 6, 0, "Level (TVA)", offset=1), _p(0x6A, "aenv_vel", "Level velocity %", 125, 70, "Level (TVA)", **VS), _p(0x6B, "aenv_v1", "Velocity to time 1", 0, 7, "Level (TVA)", KT), _p(0x6C, "aenv_v4", "Velocity to time 4", 0, 7, "Level (TVA)", KT), _p(0x6D, "aenv_kf", "Time keyfollow", 0, 7, "Level (TVA)", KT),
    *[_p(0x6E + i, f"aenv_t{i + 1}", f"Time {i + 1}", 127, (0, 0, 0, 25)[i], "Level (TVA)") for i in range(4)], *[_p(0x72 + i, f"aenv_l{i + 1}", f"Level {i + 1}", 127, 127, "Level (TVA)") for i in range(3)],
    _p(0x66, "bias_dir", "Bias direction", 0, 3, "Level (TVA)", ["Lower", "Upper", "Lower + upper", "All"]), _p(0x67, "bias_pos", "Bias position", 127, 60, "Level (TVA)", note=True), _p(0x68, "bias_level", "Bias level", 0, 7, "Level (TVA)", KT), _p(0x78, "pan_kf", "Pan keyfollow", 0, 7, "Level (TVA)", KT), _p(0x79, "pan_rand", "Random pan", 63, 0, "Level (TVA)"), _p(0x7A, "pan_alt", "Alternate pan", 127, 64, "Level (TVA)", lo=1, offset=-64),
    *_lfo(0x2D, 1), *_lfo(0x35, 2),
    _p(0x7D, "out", "Output", 0, 0, "Output and control", ["Mix", "Effect", "Direct 1", "Direct 2"]), _p(0x7E, "out_level", "Mix/effect send", 127, 127, "Output and control"), _p(0x7F, "cho_send", "Chorus send", 127, 0, "Output and control"), _p(0x80, "rev_send", "Reverb send", 127, 20, "Output and control"),
    _p(0x10, "redamper", "Redamper", 0, 0, "Output and control", ONOFF), _p(0x11, "vol_sw", "Follow volume", 0, 1, "Output and control", ONOFF), _p(0x12, "hold_sw", "Follow hold pedal", 0, 1, "Output and control", ONOFF), _p(0x13, "bend_sw", "Follow pitch bend", 0, 1, "Output and control", ONOFF), _p(0x14, "pan_sw", "Follow pan", 0, 1, "Output and control", ["Off", "Continuous", "Key-on"]),
    *[q for c in range(3) for d in range(4) for q in (_p(0x15 + 8 * c + 2 * d, f"c{c + 1}d{d + 1}", f"Control {c + 1} target {d + 1}", 0, 9 if (c, d) == (0, 0) else 0, "Output and control", DEST), _p(0x16 + 8 * c + 2 * d, f"c{c + 1}a{d + 1}", f"Control {c + 1} amount {d + 1}", 126, 73 if (c, d) == (0, 0) else 63, "Output and control", **S63))],
]
C, T = {p.key: p for p in COMMON}, {p.key: p for p in TONE}


def get(data, p: P): return data[p.at] << 4 | data[p.at + 1] if p.two else data[p.at]
def put(data, p: P, v):
    v = max(p.lo, min(p.hi, int(v)))
    if p.two: data[p.at], data[p.at + 1] = v >> 4, v & 15
    else: data[p.at] = v


def blank_common(name="New patch"):
    d = [0] * N_COMMON; d[:12] = name_bytes(name)
    for p in COMMON: put(d, p, p.default)
    d[0x0D:0x19] = efx.defaults(0); return d
def blank_tone():
    d = [0] * N_TONE
    for p in TONE: put(d, p, p.default)
    return d
def name_bytes(s): return list("".join(c if 32 <= ord(c) < 127 else "_" for c in s)[:12].ljust(12).encode("ascii"))


def problems(common, tones):
    """Anything outside Roland's documented ranges. An empty list means every byte is valid."""
    out = []
    if len(common) != N_COMMON or [len(t) for t in tones] != [N_TONE] * 4: return ["wrong data length"]
    if any(not isinstance(b, int) or not 0 <= b <= 127 for d in (common, *tones) for b in d): return ["a value is not 0-127"]
    if any(b < 32 for b in common[:12]): out.append("the name has invalid characters")
    for d, ps, w in [(common, COMMON, "")] + [(t, TONE, f"tone {i + 1} ") for i, t in enumerate(tones)]:
        for p in ps:
            if not p.lo <= get(d, p) <= p.hi or (p.two and max(d[p.at:p.at + 2]) > 15): out.append(f"{w}{p.label.lower()} is out of range")
    if common[0x0C] < 40:
        for i, f in enumerate(efx.TYPES[common[0x0C]][1]):
            if common[0x0D + i] > f["hi"]: out.append(f"effect {f['name']} is out of range")
    for i, t in enumerate(tones):
        if t[0x0C] > t[0x0D]: out.append(f"tone {i + 1} low velocity is above its high velocity")
        if t[0x0E] > t[0x0F]: out.append(f"tone {i + 1} low key is above its high key")
    return out
