# Status against the handoff specification

Version 0.15.0: stages 1 and 3, the four-tone patch editor, and the dry effects from stage 2. Stage order is now 1, 3, hardware testing, 2. "Tested" means an automated test covers it.

## Functional requirements

| ID | Status | Notes |
| --- | --- | --- |
| FR-01 Import | Done, tested | RIFF WAV and SFZ. SF2 and RF64 are not supported. |
| FR-02 Pitch | Done, tested | YIN with long-lag refinement. Low-octave ambiguity is flagged, not auto-corrected. |
| FR-03 Loops | Done, tested | Checked on the rendered audio and again on the encoded card data. Piano loops tested on 60 real recordings. |
| FR-04 Mapping | Done, tested | Gaps and overlaps are reported. |
| FR-05 Dual layer | Basic, tested | Level, pitch, delay, fades, polarity, mix or crossfade, printed to a new WAV. Each side brings its own effects rack, and the result can have another. |
| FR-06 Audition | Mostly done | Decoded card preview and loudness-matched A/B work. Morph arrives with stage 2. No scrubbing. |
| FR-07 Drums | Done, tested in software | General MIDI auto-map by name, level, pan, tuning, mute groups, channel 10, Rhythm Set export and protected write (XP-30, JV-1080). |
| FR-08 Storage | Done, tested | Relink exists in code but has no button yet. BIN files can be opened and played. |
| EQ, 27 effects, 8/12-bit, Curtis filters | Done, tested | Curtis-derived designs, not measured chip copies. The filter VCA and mixer stages of the 3372 and 3396 are not modelled. Mono fold-down is heard through the Card button. |
| JD-990 style Distortion (7 steps), Phaser, Spectrum and Enhancer | Done, tested | Added at the user's request, on top of the 27. |
| Apply effects to all | Done, tested | On by default. One rack for every sound of an instrument. |
| Ratings and report for Claude | Done, tested | Added at the user's request. Saves a file only; no network code. |
| WAV-only chorus, reverb and delay | Stage 2 | Card builds already strip these settings, with a test. |
| Morphing (two loop styles depend on it) | Stage 2 | |
| Four-tone patch editor and native effects | Done, tested in software | XP-30, JV-2080, JV-1010, XP-50/60/80, JV-1080. No sound preview of filters or effects. Category shows as a number. |
| Patch editor for JV-80 family, JD-990, XV series, Fantom FA-76 | Not built | Different patch formats. The app identifies them as such and switches editing off. |
| MIDI link | Done, tested on a simulated XP-30 only | |
| Native patches on the card | Optional, experimental | Off by default. |
| Full export package | Done, tested | BIN, SYX, dry WAV, SFZ, CSV, JSON, TXT; reopened and checked before it appears. |
| ROM build and BIN | Done, tested in software | See `CARD_FORMAT.md`. |
| SYX | Done, tested | Single patches and banks up to 128. Import, export and MIDI. |

## Release gates

| Gate | Status |
| --- | --- |
| G1 Ingest and analysis | Synthetic tests pass: 342 tones, C1-C7, at 32, 44.1 and 96 kHz. Also one recorded grand piano, 60 notes: root right for 57 of 60; one-step setup corrects the other three from their names. |
| G2 Render and DSP | Resampler and clean clock stopbands better than 90 dB (tested). Filter slope, cutoff, resonance, distortion and quantizer tested. |
| G3 Storage and ROM | Software tests pass, including limits, damage and swapped keys. Encoder signal-to-noise on a 107-sound synthetic test: worst 44 dB, median 52 dB. The 45 dB goal is missed by some bright or noisy sounds. |
| G4 Hardware | NOT TESTED on any synthesizer. |
| G5 Cross-platform | Linux: built and self-tested on Ubuntu 24.04; Mint NOT TESTED. Windows and macOS: NOT BUILT until the GitHub workflow runs. GitHub tests on Windows Server 2025, not Windows 11. |
| G6 Safe release | Two hardware writes exist: USER patches and USER rhythm sets, after a confirmation and a checked backup. No flash commands exist. |

macOS is planned as one DMG per CPU type, ad-hoc signed and not notarized. The Windows EXE is unsigned.

## Conflicts and gaps in the specification

| # | Conflict | Used so far | Needs a decision |
| --- | --- | --- | --- |
| 1 | PDF asks for a Windows installer plus ZIP and a Linux .deb; the build instructions ask for one file per system | One file per system | No |
| 2 | Page 4 says not to add offline chorus, reverb or delay; the white paper (section 8) allows printing them | **Decided**, see Product decisions below | No |
| 3 | EQ range is +/-18 dB, Q 0.1-10 on page 4 and +/-12 dB, Q 0.2-12 in the white paper | +/-18 dB, Q 0.1-10 | No |
| 4 | The spec refers to `Holley_SRJV_Interface.html` and `Holley_SRJV_Master_Plan.html`; neither is in the package | Navigation follows the PDF page list | Send them if they still matter |
| 5 | The PDF file name says v1.4, its cover says 1.5 | Treated as the same document | No |
| 6 | The SR-JV80-99 and SR-JV80-10 ROM images behind the spec's measurements are not in the package | | Useful for stage 3 decoder checks, if you have the right to use them |

## Product decisions (2026-12-28)

1. Chorus, reverb and delay are never recorded into samples for the expansion card.
2. They stay available in the software as optional effects for WAV processing and export, off by default and marked "WAV only".
3. Card builds render from the original with WAV-only effects bypassed, and the build report says so. Proven by `test_wav_only_effects_never_reach_a_card`.
4. On the synthesizer, the Roland's native effects are used wherever the model supports them.
5. All specified EQ, filter, morphing and Smart Loop functions are kept. The 27-effect catalog is unchanged; the WAV-only
   effects are additions to it.

## Known limitations

- The audio engine is Python with NumPy. 32 voices took about a third of the time available at a 512-frame buffer on
  the build machine; slower PCs may need a larger buffer.
- Sounds played far above their root can alias in the preview. Exports are not affected.
- Stereo pairs are checked in software only. How closely a real synth starts two tones together is not measured.
- Half rate storage relies on the published playback softening curve. It has not been heard on a synth.
- Sound-type detection is rule-based. Steady tones may be labelled "Lead / brass" instead of "Organ".
- Piano loops hold their level; the patch envelope makes them fade. Its times are untested starting points.
- MIDI was tested with simulated messages only, not a physical keyboard or synthesizer.
