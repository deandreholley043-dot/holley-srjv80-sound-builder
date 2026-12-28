"""The 40 onboard effects: which of a patch's 12 effect values does what, and its range.

Names, order and ranges from eldontyrellcorp/mpc-plugin-xp08 `efxdefs.h` (MIT, see THIRD_PARTY.md).
"""
from __future__ import annotations

_HZ = "200 250 315 400 500 630 800 1000 1250 1600 2000 2500 3150 4000 5000 6300 8000".split()
_LISTS = dict(lowfreq=["200 Hz", "400 Hz"], hifreq=["4000 Hz", "8000 Hz"], damp=[h + " Hz" for h in _HZ] + ["Bypass"], freq=[h + " Hz" for h in _HZ],
              q=["0.5", "1.0", "2.0", "4.0", "9.0"], fbmode=["Normal", "Cross"], phase=["Normal", "Invert"], speed=["Slow", "Fast"], ratio=["1.5:1", "2:1", "4:1", "100:1"],
              revtype=["Room 1", "Room 2", "Stage 1", "Stage 2", "Hall 1", "Hall 2"], gatetype=["Normal", "Reverse", "Sweep 1", "Sweep 2"], filter3=["Off", "LPF", "HPF"],
              filter2=["LPF", "BPF"], postgain=["0 dB", "+6 dB", "+12 dB", "+18 dB"], amp=["Small", "Built-in", "2-stack", "3-stack"])
_RAW = [
    ("STEREO-EQ", "LowFreq=llowfreq; Low Gain=s15; Hi Freq=lhifreq; Hi Gain=s15; P1 Freq=ldamp; P1 Q=lq; P1 Gain=s15; P2 Freq=ldamp; P2 Q=lq; P2 Gain=s15; Level=r"),
    ("OVERDRIVE", "Drive=r; Pan=pan; Amp Type=lamp; Low Gain=s15; Hi Gain=s15; Level=r"),
    ("DISTORTION", "Drive=r; Pan=pan; Amp Type=lamp; Low Gain=s15; Hi Gain=s15; Level=r"),
    ("PHASER", "Manual=t126; Rate=t125; Depth=r; Resonance=r; Mix=r; Pan=pan; Level=r"),
    ("SPECTRUM", "Band 1=s15; Band 2=s15; Band 3=s15; Band 4=s15; Band 5=s15; Band 6=s15; Band 7=s15; Band 8=s15; Width=n; Pan=pan; Level=r"),
    ("ENHANCER", "Sens=r; Mix=r; Low Gain=s15; Hi Gain=s15; Level=r"),
    ("AUTO-WAH", "Filter=lfilter2; Rate=t125; Depth=r; Sens=r; Manual=r; Peak=r; Level=r"),
    ("ROTARY", "Hi Slow=t125; Low Slow=t125; Hi Fast=t125; Low Fast=t125; Speed=lspeed; Hi Accel=r15; Low Accel=r15; Hi Level=r; Low Level=r; Separation=r; Level=r"),
    ("COMPRESSOR", "Sustain=r; Attack=r; Pan=pan; Post Gain=lpostgain; Low Gain=s15; Hi Gain=s15; Level=r"),
    ("LIMITER", "Thresh=r; Release=r; Ratio=lratio; Pan=pan; Gain=lpostgain; Low Gain=s15; Hi Gain=s15; Level=r"),
    ("HEXA-CHORUS", "Pre Dly=t125; Rate=t125; Depth=r; Dly Dev=r; Dpt Dev=s20; Pan Dev=r; Balance=bal; Level=r"),
    ("TREMOLO-CHORUS", "Pre Dly=t125; ChoRate=t125; Cho Dpt=r; TrmRate=t125; Trm Sep=r; Phase=ph; Balance=bal; Level=r"),
    ("SPACE-D", "Pre Dly=t125; Rate=t125; Depth=r; Phase=ph; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("STEREO-CHORUS", "Filter=lfilter3; Cutoff=lfreq; Pre Dly=t125; Rate=t125; Depth=r; Phase=ph; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("STEREO-FLANGER", "Filter=lfilter3; Cutoff=lfreq; Pre Dly=t125; Rate=t125; Depth=r; Phase=ph; Fbk=fb; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("STEP-FLANGER", "Pre Dly=t125; Rate=t125; Depth=r; Fbk=fb; Step Rate=t125; Phase=ph; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("STEREO-DELAY", "Mode=lfbmode; Delay L=t126; Delay R=t126; Phase L=lphase; Phase R=lphase; Fbk=fb; HF Damp=ldamp; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("MODULATION-DELAY", "Mode=lfbmode; Delay L=t126; Delay R=t126; Fbk=fb; HF Damp=ldamp; Rate=t125; Depth=r; Phase=ph; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("TRIPLE-TAP-DELAY", "Delay L=t125; Delay R=t125; Delay C=t125; Fbk=fb; HF Damp=ldamp; Level L=r; Level R=r; Level C=r; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("QUADRUPLE-TAP-DELAY", "Delay 1=t125; Delay 2=t125; Delay 3=t125; Delay 4=t125; Level 1=r; Level 2=r; Level 3=r; Level 4=r; Fbk=fb; HF Damp=ldamp; Balance=bal; Level=r"),
    ("TIME-CONTROL-DELAY", "Delay=t120; Feedback=fb; Accel=r15; HF Damp=ldamp; Pan=pan; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("2VOICE-PITCH-SHIFTER", "Mode=n; CoarseA=s24; CoarseB=s24; Fine A=fine; Fine B=fine; PreDlyA=t126; PreDlyB=t126; Pan A=pan; Pan B=pan; Lvl Bal=ab; Balance=bal; Level=r"),
    ("FBK-PITCH-SHIFTER", "Mode=n; Coarse=s24; Fine=fine; Pre Dly=t126; Feedback=fb; Pan=pan; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("REVERB", "Type=lrevtype; Pre Dly=t125; Time=r; HF Damp=ldamp; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("GATE-REVERB", "Type=lgatetype; Pre Dly=t125; Gate Time=t99; Low Gain=s15; Hi Gain=s15; Balance=bal; Level=r"),
    ("OVERDRIVE>CHORUS", "Drive=r; Pan=pan; Pre Dly=t125; Rate=t125; Depth=r; Balance=bal; Level=r"),
    ("OVERDRIVE>FLANGER", "Drive=r; Pan=pan; Pre Dly=t125; Rate=t125; Depth=r; Fbk=fb; Balance=bal; Level=r"),
    ("OVERDRIVE>DELAY", "Drive=r; Pan=pan; Delay=t126; Fbk=fb; HF Damp=ldamp; Balance=bal; Level=r"),
    ("DISTORTION>CHORUS", "Drive=r; Pan=pan; Pre Dly=t125; Rate=t125; Depth=r; Balance=bal; Level=r"),
    ("DISTORTION>FLANGER", "Drive=r; Pan=pan; Pre Dly=t125; Rate=t125; Depth=r; Fbk=fb; Balance=bal; Level=r"),
    ("DISTORTION>DELAY", "Drive=r; Pan=pan; Delay=t126; Fbk=fb; HF Damp=ldamp; Balance=bal; Level=r"),
    ("ENHANCER>CHORUS", "Sens=r; Mix=r; Pre Dly=t125; Rate=t125; Depth=r; Balance=bal; Level=r"),
    ("ENHANCER>FLANGER", "Sens=r; Mix=r; Pre Dly=t125; Rate=t125; Depth=r; Fbk=fb; Balance=bal; Level=r"),
    ("ENHANCER>DELAY", "Sens=r; Mix=r; Delay=t126; Fbk=fb; HF Damp=ldamp; Balance=bal; Level=r"),
    ("CHORUS>DELAY", "Cho Dly=t125; ChoRate=t125; Cho Dpt=r; Cho Bal=bal; Delay=t126; Dly Fbk=fb; HF Damp=ldamp; Dly Bal=bal; Level=r"),
    ("FLANGER>DELAY", "Flg Dly=t125; FlgRate=t125; Flg Dpt=r; Flg Fbk=fb; Flg Bal=bal; Delay=t126; Dly Fbk=fb; HF Damp=ldamp; Dly Bal=bal; Level=r"),
    ("CHORUS>FLANGER", "Cho Dly=t125; ChoRate=t125; Cho Dpt=r; Cho Bal=bal; Flg Dly=t125; FlgRate=t125; Flg Dpt=r; Flg Fbk=fb; Flg Bal=bal; Level=r"),
    ("CHORUS/DELAY", "Cho Dly=t125; ChoRate=t125; Cho Dpt=r; Cho Bal=bal; Delay=t126; Dly Fbk=fb; HF Damp=ldamp; Dly Bal=bal; Level=r"),
    ("FLANGER/DELAY", "Flg Dly=t125; FlgRate=t125; Flg Dpt=r; Flg Fbk=fb; Flg Bal=bal; Delay=t126; Dly Fbk=fb; HF Damp=ldamp; Dly Bal=bal; Level=r"),
    ("CHORUS/FLANGER", "Cho Dly=t125; ChoRate=t125; Cho Dpt=r; Cho Bal=bal; Flg Dly=t125; FlgRate=t125; Flg Dpt=r; Flg Fbk=fb; Flg Bal=bal; Level=r"),
]
# damp lists in STEREO-EQ stop at 8000 Hz in the manual's frequency list; "Bypass" is only for HF damp
_SPAN = dict(r=127, r15=15, n=4, ph=90, pan=127, bal=100, ab=100, fb=98, fine=100)


def _field(t):
    name, k = t.split("="); words = None; off = 0
    if k[0] == "l":
        words = _LISTS[k[1:]]
        if k == "ldamp" and "Freq" in name: words = words[:-1]
        hi = len(words) - 1
    elif k[0] == "t": hi = int(k[1:])
    elif k[0] == "s": hi = 2 * int(k[1:]); off = -hi // 2
    else: hi = _SPAN[k]; off = {"pan": -64, "fine": -50, "n": 1, "fb": -49}.get(k, 0)
    low = name.lower()
    if k in ("pan", "fine", "fb", "bal", "ab") or k[0] == "s": d = {"pan": 64}.get(k, (hi + 1) // 2)
    elif k[0] == "l": d = hi if k == "ldamp" and "Freq" not in name else 0
    elif low == "level" or low.startswith("level"): d = 110
    elif "rate" in low or "slow" in low: d = 20
    elif "fast" in low: d = 90
    elif "depth" in low or "dpt" in low: d = 40
    elif "pre" in low or low in ("cho dly", "flg dly"): d = 15
    elif k[0] == "t": d = hi * 3 // 4
    else: d = hi // 2
    return dict(name=name, hi=hi, offset=off, words=words, default=d)


TYPES = [(n, [_field(t) for t in r.split("; ")]) for n, r in _RAW]
NAMES = [f"{i + 1:02d} {n.replace('>', ' > ').title()}" for i, (n, _) in enumerate(TYPES)]
def defaults(t: int): f = [x["default"] for x in TYPES[t][1]]; return f + [0] * (12 - len(f))
