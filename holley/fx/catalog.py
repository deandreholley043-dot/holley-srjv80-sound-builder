"""Every dry effect, its controls and limits. The page, the validator and the renderer all read this one list.

There is deliberately no chorus, reverb or delay here: whatever is in this list may be printed onto a card.
"""
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class P:
    key: str
    label: str
    default: float | str
    lo: float = 0.0
    hi: float = 0.0
    unit: str = ""
    dec: int = 1
    log: bool = False
    choices: tuple = ()            # ((value, label), ...)
    tip: str = ""
    zero: str = ""                 # what the lowest value is called


@dataclass(frozen=True)
class FX:
    key: str
    name: str
    group: str
    params: tuple
    about: str = ""


GROUPS = {"curtis": "Curtis-derived filters", "jd": "JD-990 style", "filter": "Filters", "digital": "Vintage digital", "analog": "Analog color",
          "dynamics": "Dynamics", "stereo": "Stereo", "pitch": "Pitch", "clean": "Cleanup"}
MAX_SLOTS = 8

_onoff = (("off", "Off"), ("on", "On"))
_thr = P("threshold", "Threshold", -18, -48, 0, " dB")
_ratio = P("ratio", "Ratio", 3, 1, 10, " : 1")
_att = P("attack", "Attack", 10, .1, 100, " ms", 1, True)
_rel = P("release", "Release", 150, 10, 2000, " ms", 0, True)
_knee = P("knee", "Knee", 6, 0, 24, " dB")
_drive = P("drive", "Drive", 6, 0, 36, " dB")
_bias = P("bias", "Asymmetry", 0, 0, 100, " %", 0, tip="Adds even harmonics")
_tone = P("tone", "Tone", 20000, 1000, 20000, " Hz", 0, True, tip="Softens the highs. 20,000 Hz leaves them alone.")
_f = lambda d: P("freq", "Frequency", d, 20, 20000, " Hz", 0, True)
_q = lambda d, hi=10: P("q", "Q", d, .1, hi, "", 2, True)
_slope = P("slope", "Slope", "24", choices=(("12", "12 dB per octave"), ("24", "24 dB per octave"), ("48", "48 dB per octave")))
_mod = (P("mod", "Movement", "off", choices=(("off", "None"), ("sweep", "One sweep"), ("lfo", "Repeating (LFO)"))),
        P("depth", "Movement range", 2, -4, 4, " oct", 2, tip="How far the cutoff moves, in octaves. Negative moves down."),
        P("up_ms", "Sweep time", 800, 1, 20000, " ms", 0, True), P("down_ms", "Return time", 0, 0, 20000, " ms", 0, zero="Stays there"),
        P("rate", "LFO speed", .2, .05, 20, " Hz", 2, True), P("phase", "LFO start", 0, 0, 360, "°", 0))
_sound = (P("sound", "Sound", "clean", choices=(("clean", "Clean"), ("driven", "Driven")), tip="Clean adds no distortion. Driven overloads inside the filter."),
          P("drive", "Drive", 0, -18, 12, " dB", tip="Used by the Driven sound"),
          P("os", "Oversampling", "4", choices=(("1", "Off"), ("2", "2 times"), ("4", "4 times"), ("8", "8 times")), tip="Used by the Driven sound to keep it free of digital harshness"))
_cut = P("cutoff", "Cutoff", 8000, 20, 14000, " Hz", 0, True, tip="Where the filter is 3 dB down at the current resonance")
_res = P("res", "Resonance", 15, 0, 100, " %", 0)
_osc = P("osc", "Self-oscillation", "off", choices=_onoff, tip="Experimental. Lets a Driven filter ring by itself near 100 % resonance. The level stays limited.")
_mat = P("material", "Best for", "held", choices=(("held", "Notes and pads"), ("hits", "Drums and hits")))
_color = lambda bits, clock, dither: (
    P("bits", "Bit depth", bits, 4, 16, " bit", 0), P("clock", "Sample clock", clock, 0, 32000, " Hz", 0, zero="Original"),
    P("alias", "Clock character", "clean", choices=(("clean", "Clean"), ("hold", "Vintage steps"), ("creative", "Creative aliasing")), tip="Clean removes everything the clock cannot carry. Vintage steps keeps the staircase edge of old converters. Creative aliasing folds highs back down on purpose."),
    P("dither", "Dither", dither, choices=(("off", "Off"), ("tpdf", "Smooth (TPDF)"), ("rpdf", "Rough (RPDF)"))), P("drive", "Input drive", 0, -18, 18, " dB"), P("clip", "Soft clip", "off", choices=_onoff),
    P("post", "Smoothing filter", 0, 0, 14000, " Hz", 0, zero="Off"), P("poles", "Smoothing slope", "1", choices=(("1", "6 dB per octave"), ("2", "12 dB per octave"))))

LIST = (
    # five filters modelled on published descriptions of the Curtis parts; see docs/ENGINEERING.md for what is known and what is assumed
    FX("cem3320", "3320 type, classic four-pole", "curtis", (P("mode", "Response", "lp", choices=(("lp", "Low-pass, 24 dB"), ("hp", "High-pass, 24 dB"), ("bp", "Band-pass, 12 + 12 dB"), ("ap", "Phase shift")), tip="Phase shift makes notches when Mix is near 50 %"), _cut, _res) + _sound + (_osc,) + _mod,
       "Clean and firm. The low end gets thinner as resonance rises."),
    FX("cem3328", "3328 type, adjustable low end", "curtis", (_cut, _res, P("comp", "Keep low end", 50, 0, 100, " %", 0, tip="How much of the low-end loss from resonance is given back")) + _sound + (_osc,) + _mod,
       "Like the classic, but you choose how much low end survives resonance."),
    FX("cem3350", "3350 type, dual filter", "curtis", (
        P("mode", "Filter 1", "lp", choices=(("lp", "Low-pass"), ("hp", "High-pass"), ("bp", "Band-pass"))), P("cutoff", "Frequency 1", 5000, 20, 14000, " Hz", 0, True), P("q", "Q 1", 1, .5, 100, "", 2, True, tip="Above 20 is experimental and can ring very loudly"),
        P("mode2", "Filter 2", "off", choices=(("off", "Off"), ("lp", "Low-pass"), ("hp", "High-pass"), ("bp", "Band-pass"))), P("cutoff2", "Frequency 2", 1500, 20, 14000, " Hz", 0, True), P("q2", "Q 2", 1, .5, 100, "", 2, True, tip="Above 20 is experimental and can ring very loudly"),
        P("route", "Routing", "serial", choices=(("serial", "One after the other"), ("parallel", "Side by side"))),
        P("level", "Hold steady", "peak", choices=(("peak", "The resonant peak"), ("pass", "The level below the peak"))),) + _sound + _mod,
       "Two separate 12 dB filters. Good for vocal and moving pad tones."),
    FX("cem3372", "3372 type, full-bodied", "curtis", (_cut, _res) + _sound + (_osc,) + _mod, "The low end stays full as resonance rises."),
    FX("cem3396", "3396 type, even level", "curtis", (_cut, _res, P("fm", "Filter FM", 0, 0, 100, " %", 0, tip="The sound moves its own cutoff. Adds edge and growl.")) + _sound + (_osc,) + _mod, "Half the low-end loss is made up, so the overall level stays even."),
    # after the group A effects of the Roland JD-800 and JD-990: same types, names, controls and ranges; the sound itself is our own design
    FX("jddist", "Distortion, 7 steps", "jd", (P("type", "Step", "1", choices=(("1", "1  Mellow Drive"), ("2", "2  Overdrive"), ("3", "3  Cry Drive"), ("4", "4  Mellow Dist"), ("5", "5  Light Dist"), ("6", "6  Fat Dist"), ("7", "7  Fuzz Dist")), tip="From soft tube amp to full fuzz. Each step has its own bend and tone."),
        P("drive", "Drive", 50, 0, 100, "", 0), P("level", "Level", 100, 0, 100, "", 0, tip="100 keeps the peak where it was")), "Seven distortions, from mellow tube amp to aggressive fuzz."),
    FX("jdphase", "Phaser", "jd", (P("manual", "Manual", 1000, 50, 15000, " Hz", 0, True, tip="The frequency it moves around"), P("rate", "Rate", .5, .1, 10, " Hz", 2, True), P("depth", "Depth", 60, 0, 100, "", 0), P("res", "Resonance", 30, 0, 100, "", 0, tip="Higher is sharper and stranger"),
        P("pmix", "Phase mix", 100, 0, 100, "", 0, tip="Level of the phase-shifted sound. 100 gives the deepest notches.")), "A slow swirl. It keeps moving, so match its speed to the loop."),
    FX("jdspec", "Spectrum, 6 bands", "jd", (*(P(f"b{i}", f, 0, -15, 15, " dB") for i, f in enumerate(("250 Hz", "500 Hz", "1 kHz", "2 kHz", "4 kHz", "8 kHz"), 1)), P("width", "Bandwidth", 3, 1, 5, "", 0, tip="Shared by all bands. 1 is wide and smooth, 5 is narrow and ringing.")), "Six fixed bands with one shared bandwidth. Narrow and boosted, it sounds hollow and vocal."),
    FX("jdenh", "Enhancer", "jd", (P("sens", "Sens", 50, 0, 100, "", 0, tip="How easily new overtones are made"), P("mix", "Harmonics", 40, 0, 100, "", 0, tip="How much of the new overtones is added")), "Makes new upper overtones and mixes them in. Adds sparkle that an equalizer cannot."),
    FX("lowpass", "Low-pass", "filter", (_f(8000), _q(.71), _slope)), FX("highpass", "High-pass", "filter", (_f(80), _q(.71), _slope)),
    FX("bandpass", "Band-pass", "filter", (_f(1000), _q(1))), FX("notch", "Notch", "filter", (_f(1000), _q(2))),
    FX("resonant", "Resonant low-pass", "filter", (_f(3000), _q(4, 20), P("slope", "Slope", "12", choices=_slope.choices[:2]))),
    FX("bit8", "8-bit", "digital", _color(8, 16000, "off"), "Old 8-bit sampler sound."), FX("bit12", "12-bit", "digital", _color(12, 24000, "tpdf"), "Warm early-sampler sound."),
    FX("crusher", "Bitcrusher", "digital", (P("bits", "Bit depth", 6, 2, 16, " bit", 0), P("clock", "Sample clock", 8000, 500, 32000, " Hz", 0), P("drive", "Input drive", 0, -18, 18, " dB")), "Rough on purpose: aliasing and coarse steps."),
    FX("reducer", "Sample-rate reduction", "digital", (P("factor", "Reduce by", 2, 1, 16, " ×", 1), P("alias", "Clock character", "clean", choices=_color(8, 0, "off")[2].choices))),
    FX("digsat", "Digital saturation", "digital", (P("drive", "Drive", 6, 0, 36, " dB"), P("bits", "Bit depth", 16, 4, 16, " bit", 0)), "Hard-edged overload, like a converter pushed past its limit."),
    FX("tape", "Tape saturation", "analog", (_drive, _bias, P("tone", "Tone", 14000, 1000, 20000, " Hz", 0, True))), FX("tube", "Tube saturation", "analog", (_drive, P("bias", "Asymmetry", 40, 0, 100, " %", 0, tip="Adds even harmonics"), _tone)),
    FX("softclip", "Soft clipping", "analog", (_drive, P("threshold", "Starts bending at", -6, -24, 0, " dB"), _tone)), FX("warmth", "Analog warmth", "analog", (P("amount", "Amount", 40, 0, 100, " %", 0),), "A little fullness, gentle harmonics and softer highs."),
    FX("overdrive", "Overdrive", "analog", (P("drive", "Drive", 18, 0, 36, " dB"), P("bias", "Asymmetry", 20, 0, 100, " %", 0), P("tone", "Tone", 5000, 1000, 20000, " Hz", 0, True))),
    FX("compressor", "Compressor", "dynamics", (_thr, _ratio, _att, _rel, _knee)), FX("limiter", "Limiter", "dynamics", (P("push", "Input", 0, 0, 24, " dB"), P("ceiling", "Ceiling", -1, -24, 0, " dB"), P("attack", "Look ahead", 2, .1, 20, " ms", 1, True), P("release", "Release", 100, 10, 2000, " ms", 0, True))),
    FX("expander", "Expander", "dynamics", (P("threshold", "Threshold", -40, -80, 0, " dB"), P("ratio", "Ratio", 2, 1, 10, " : 1"), P("range", "Most reduction", 30, 0, 80, " dB", 0), _att, _rel, _knee)),
    FX("gate", "Noise gate", "dynamics", (P("threshold", "Threshold", -50, -80, 0, " dB"), P("range", "Closed level", -80, -80, 0, " dB", 0), P("attack", "Opens in", 1, .1, 100, " ms", 1, True), P("hold", "Hold", 50, 0, 2000, " ms", 0), _rel)),
    FX("transient", "Transient shaper", "dynamics", (P("attack", "Attack", 3, -6, 6, " dB"), P("sustain", "Sustain", 0, -6, 6, " dB"))),
    FX("widen", "Stereo widening", "stereo", (P("width", "Width", 140, 100, 200, " %", 0),), "Only for stereo WAV export. Card sounds are mono."), FX("narrow", "Stereo narrowing", "stereo", (P("width", "Width", 50, 0, 100, " %", 0),)),
    FX("midside", "Mid-side", "stereo", (P("mid", "Middle", 0, -24, 12, " dB"), P("side", "Sides", 0, -24, 12, " dB"))),
    FX("detune", "Detuning", "pitch", (P("cents", "Amount", 8, 0, 50, " cents"), P("voices", "Copies", "both", choices=(("both", "One up, one down"), ("up", "Up"), ("down", "Down"))), P("level", "Copy level", -3, -48, 6, " dB"), _mat), "Fixed, slightly out-of-tune copies. Nothing moves, so it loops."),
    FX("harmonizer", "Harmonizer", "pitch", (P("semi1", "Voice 1", 7, -24, 24, " st", 0), P("level1", "Level 1", -6, -48, 6, " dB"), P("semi2", "Voice 2", 12, -24, 24, " st", 0), P("level2", "Level 2", -48, -48, 6, " dB", zero="Off"), P("offset", "Voices start after", 0, 0, 40, " ms"), _mat)),
    FX("shifter", "Pitch shifter", "pitch", (P("semi", "Semitones", 0, -24, 24, " st", 0), P("cents", "Cents", 0, -100, 100, " cents"), P("length", "Length", "keep", choices=(("keep", "Keep the length"), ("tape", "Change it, like tape speed"))), _mat)),
    FX("octave", "Octave doubler", "pitch", (P("down", "Octave below", -6, -48, 6, " dB", zero="Off"), P("up", "Octave above", -48, -48, 6, " dB", zero="Off"), _mat)),
    FX("lowcut", "Rumble and DC filter", "clean", (P("freq", "Below", 10, 5, 40, " Hz", 0),), "Removes what cannot be heard but wastes level."),
)
ALL = {f.key: f for f in LIST}
THE_27 = [f.key for f in LIST if f.group not in ("curtis", "clean", "jd")]
