# Test report, version 0.15.0 (2026-12-31)

457 automated tests pass on Linux with Python 3.13. **No physical synthesizer, MIDI interface or expansion card was used.**

| Requirement | Result | How |
| --- | --- | --- |
| Edit each tone alone | Pass | Changing one tone leaves every other byte of the patch unchanged |
| Edit several tones together | Pass | Only selected tones change; one undo restores them |
| MIDI send and receive | Pass, simulated | A simulated XP-30 rejects long, fast or badly formed packets |
| Wave selection | Pass | Card, internal, built-in board and other board waves |
| Patch import and export | Pass | Single patches and banks return byte for byte |
| Parameters against documentation | Pass | One-off comparison, not part of the 457 tests: 634 patch fields match across three independent transcriptions of Roland's tables |
| Existing patch data preserved | Pass | Opening every page with every setting visible changes nothing. Out-of-range patches are refused |
| Checksums | Pass | Includes examples printed in Roland's manuals |
| USER memory protected | Pass, simulated | No USER byte changes without confirmation, during live edit, or with Exclusive Protect on |
| Combined WAV to card | Pass | Printed WAV was built into a BIN and verified by the separate reader |
| Drum names to keys | Pass | 43 names checked, plus repeats, numbering and strengths |
| Rhythm Sets | Pass, simulated | Roland's two printed examples reproduced; kit of over 30 drums built, exported and read back; writes need confirmation and a checked backup |
| Dry effects | Pass | 118 tests: exact bypass, repeatability, extreme settings, slope, cutoff, resonance, distortion, quantizer, aliasing, dynamics, pitch, card build and the page |
| Stereo instruments | Pass | 25 tests: each side reaches its own wave, equal length and loop, balance kept, swapped sides caught, patches rebuilt and restored |
| Apply effects to all | Pass | 8 tests: one rack and one undo for the instrument, roots, locked loops, older projects, SFZ export, card warning |
| Ratings and report | Pass | 6 tests: contents, no folder names, run again with identical decisions, parts, cancel, damage, older projects |
| Half rate storage | Pass | 15 tests: same pitch and level, treble within 0.1 dB after playback softening, nothing folds back, exact loops, stereo, drums, export |
| Existing features | Pass | All earlier tests still run |
| Linux AppImage | Built, self-test passed | Ubuntu 24.04 |
| Windows EXE | NOT BUILT | Needs the GitHub repository |
| macOS DMG | NOT BUILT | Needs the GitHub repository |
| Patches heard on hardware | NOT TESTED | |
| Card in a real synthesizer | NOT TESTED | |

## Piano loops on real recordings

60 notes of a grand piano, A0 to C8, at two strengths (Salamander Grand Piano V3 by Alexander Holm, CC BY 3.0; used for
testing only, not included in the app).

| Measure | Earlier loop finder | Piano loop |
| --- | --- | --- |
| Notes with a loop that passes the checks | 18 | 52 |
| Level swing while held for 10 seconds, A0 to F#5, typical | 3.3 dB | 0.3 dB |
| Same, worst note | 13.4 dB | 1.6 dB |
| Overtone levels against the recording at the blend, typical | not measured | 0.1 dB |

The swings compare each finder's first choice on the notes where the piano loop passes. The remaining 8 notes, all D#7 or
higher or C7 played softly, play once without a loop. These are measurements; nobody has judged the sound by ear yet.

## Evening notes on the same recordings

| 30 notes per strength | Volume differences | Tone differences |
| --- | --- | --- |
| Hard, as recorded | 1.9 to 0.0 dB | 3.6 to 1.9 dB |
| Soft, as recorded | 2.4 to 0.0 dB | 3.8 to 1.7 dB |
| Hard, made uneven on purpose | 4.1 to 0.0 dB | 4.1 to 2.1 dB |
| Soft, made uneven on purpose | 4.8 to 1.5 dB | 4.4 to 1.9 dB |

Differences are from the smooth trend across the keys, in RMS dB. About half of the tone damage added on purpose was removed.
One very quiet note reached the 9 dB limit and stayed 8 dB low. Nobody has judged the sound by ear yet.

## Bug hunt for 0.7.x

Unusual and damaged WAV files went through every feature, and random clicking (over 6,000 actions) used the whole window
with a simulated XP-30. No crash or damaged project was seen in the window. These bugs were found and fixed, each with a test:

1. One very short sound stopped New piano for the whole selection.
2. Two instruments or kits with the same name stopped the package or overwrote each other's file.
3. One silent patch stopped every patch from being exported.
4. A drum above D7 stopped the package, instead of being left out with a warning.
5. Long names could pass Windows' path limit or end in a space or dot.
6. Even out could push a loud sound into clipping on export.
7. A loop in silence got an undefined score.
8. SYX files saved without typing the ending had none.
9. A root of C-1 tuned to -100 cents stopped the card build with an unhelpful message.
10. A patch using an instrument that was no longer on the card could give an unhelpful message.

## Pads on real recordings

Eight pads supplied by the user (Ensoniq, E-mu, Yamaha, Casio; not included in the app). The earlier finder passed none. The pad loop passes
seven; the eighth is one long fading sweep and is left whole. At the join, single tones sink by 1.0 dB on average, against 3.4 dB with an
ordinary crossfade at the same place. All 22 samples supplied so far get the root in their file name, and none of the 14 bells and pianos is
mistaken for a pad. The seven loops are 0.8 to 2.7 seconds long, limited by how long the keys were held.

## Stereo on real recordings

22 recordings from hardware keyboards were imported. The app recommended stereo for 10: pads, bells and one piano-guitar mix. It
kept 12 in mono: one mono file and 11 whose sides matched 98% or more, including every plain piano. All 22 built into one verified
card. Space rose from 2,091 KB to 3,011 KB. All four looped pads kept a loop that passed on both sides, with equal loop points.

## Half rate on the same recordings

7 of the 22 sounds were dark enough. Storing them at half rate took the stereo card from 3,011 KB to 2,563 KB. All four looped
sounds kept a loop with no step at the join, and tuning did not change.

## Dry effects, measured

| Check | Result |
| --- | --- |
| Cutoff of the four four-pole types, 100 Hz to 10 kHz, resonance 0 to 90 % | -3.0 dB where displayed, within 0.03 dB |
| Slope | 24 dB per octave |
| Low end at full resonance | 3320 type more than 13 dB down, 3396 type 6 dB down, 3372 type less than 1 dB down |
| Driven distortion, 220 Hz at -6 dBFS | 3320 type 0.10 %, 3372 and 3396 types 0.96 % |
| Quantizer noise | 8-bit 49.4 dB, 12-bit 74.0 dB (ideal 49.9 and 74.0) |
| Clean clock rejection | Better than 114 dB (goal 90 dB) |
| Pitch shifts from -12 to +24 semitones | Within 0.05 cents on a steady tone |

All ten presets were run on the 22 recordings supplied by the user. Eight presets keep all seven pad loops valid. Motion pad's slow wobble does not line up
with the loop on three pads. The two sweep presets move inside the loop on six of seven pads; **Fit sweep and loop** fixes all of them, with sweeps of
0.6 to 2.5 seconds. A card with seven pads in Warm
12-bit passed verification.

About 2,100 random actions centred on the new page caused no crash.

## Bells on real recordings

Seven bell samples supplied by the user (Alesis, Korg, E-mu and others; not included in the app). Before the fix, the first was looped and
faded, and four had the wrong root. Now all seven are left whole, all seven roots match their file names and are confirmed by an
overtone in the sound, and each becomes its own instrument. Together they fill 8% of a card, which passed verification.

## First hardware test, in a safe order

1. Synth, **Identify**.
2. **Back up USER patches**, all 128. Keep that file.
3. **Get the current patch**, then compare a few values with the XP-30's screen.
4. **Hear this patch now** with an internal wave. Nothing is stored.
5. **Live edit**: move the cutoff of one tone.
6. Only then try **Write to USER memory** on one patch you do not need.
