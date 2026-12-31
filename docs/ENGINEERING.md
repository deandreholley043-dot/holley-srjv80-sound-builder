# Engineering specification, version 0.15.0

## Modules

| Module | Role |
| --- | --- |
| `holley/patch/params.py` | Every XP-30 patch parameter: offset, range, size and label |
| `holley/patch/profiles.py` | One profile per model family: model ID, common length, slots, built-in boards, missing parameters |
| `holley/patch/syx.py` | Builds and parses SysEx. Checks addresses, device ID, length and checksum |
| `holley/patch/model.py` | Patch object, templates, linking tones to card waves |
| `holley/midi/link.py` | Identify, read, back up, send, live edit, protected write |
| `holley/midi/sim.py` | Simulated XP-30 for tests and the self-test. It rejects bad packets |
| `holley/fx/` | Dry effects. `catalog.py` is the only list of effects, controls and limits |
| `holley/card/half.py` | Half rate storage: filter, exact loops, and the brightness test |
| `holley/stereo.py` | Decides whether stereo is worth it, checks loops on each side, rebuilds patch tones |
| `holley/layer.py` | Prints two sounds into one WAV |
| `holley/ui/patchpage.py`, `holley/ui/layerpage.py` | Interface only |

## SysEx

| Item | Value | Source |
| --- | --- | --- |
| Model ID, commands | 6AH; DT1 12H, RQ1 11H | XP-30 Owner's Manual |
| Temporary patch, USER patch n | `03 00 00 00`, `11 n-1 00 00` | XP-30 Owner's Manual |
| Common and tone blocks | Offsets `00 00`, `10 00`, `12 00`, `14 00`, `16 00` | XP-30 Owner's Manual |
| Tone length | 129 bytes | XP-30 Owner's Manual |
| Common length | 74 (XP-30, JV-2080, JV-1010), 73 (XP-50/60/80), 72 (JV-1080) | Manuals, and public transcriptions listed in `profiles.py` |
| Packets | At most 128 data bytes, at least 20 ms apart | XP-30 Owner's Manual |
| Checksum | Two's complement of address plus data, 7 bits | XP-30 Owner's Manual |

Versions before 0.4.0 sent each 129-byte tone in one packet, one byte over Roland's limit. A tone is now sent as 128 + 1.
The reader accepts both forms, because some synths are reported to send unsplit dumps.

## Safety rules in the code

1. `write_user` is the only function that writes permanent memory. It refuses to run without `confirmed=True`, which only
   the confirmation dialog passes.
2. It makes a backup, reads the backup file back and compares it before the first write. Backups are never replaced.
3. Every written patch is read back and compared.
4. Cancel works during the backup. Once writing starts it finishes, so a bank is not left half-written.
5. Live edits go only to the temporary area. Only changed bytes are sent, and the newest state wins.
6. Models with a different patch format cannot be edited, exported or sent to.
7. The app never sends flash or card programming commands.

## Combining two sounds

Each side is rendered with its own edits and loop, resampled to 32 kHz, pitch-shifted by resampling, faded, delayed and
scaled. The sides are then mixed, or crossfaded with an equal-power curve. The result is a 24-bit mono WAV saved as a new
original, with its settings stored in the project. Limit: 60 seconds here, 31.7 seconds for one sound on a card.

## Piano loops

`holley/pianoloop.py`: overtones are measured around the blend with a windowed Fourier transform (up to 120, down to -70 dB).
The loop length is the one that moves them least, weighted by strength, when each is set to a whole number of cycles per loop.
Phases are taken at the middle of the blend, so the recording and the steady tone line up there. The blend ends before the
loop starts, so the loop is exactly periodic. It is rebuilt at 32 kHz for the card, not resampled. Up to three starts are
offered, each moved slightly to avoid a moment when the strings cancel.

`holley/piano.py`: setup, strength order, and root correction. A file name overrides a detected root only when at least three
notes agree with their names and the detected note is missing or off by whole octaves.

## Pad loops

`holley/padloop.py`: the held part is found from the level curve, ending where the release starts. Up to 64 tones are separated in one
Fourier transform. Each is turned in phase and levelled gradually along the loop, by less than half a cycle and at most 12 dB, so that it
agrees with the audio just before the loop start. A crossfade of up to 350 ms then joins them. Loops are chosen for similar tone at both
ends and for length, and are rebuilt at 32 kHz for the card. Checks: seam, dips of single tones during the blend, and the change of tone at
the return against the pad's own movement.

## Stereo instruments

`Instrument.stereo` makes `card_waves()` return a left and a right wave for each strength. A right wave's key in patches is the
layer number plus 1000, so older links stay valid. `_prepare()` renders the sound once in stereo and splits it last, so both sides
share length, loop, root and tuning, and one gain covers the whole instrument. Verification looks up each side by itself, so swapped
sides fail. Stereo is advised when the middle left/right correlation is below 0.98, at most two strengths exist, and the sound is
not a bass, single-cycle wave or drum. Paired tones use structure 1, output Mix, pan 0 and 127, and no random or alternate pan.

## Half rate storage

`Asset.half_rate` halves the 32 kHz render just before encoding and raises the root by 12. The filter keeps up to 7.2 kHz, is silent
from 8 kHz, and corrects for playback softening, which follows the stored samples and would otherwise start an octave lower. The
loop is moved past the filter's reach, so it repeats exactly. Odd crossfaded loops are shortened by one sample; other odd loops are
written out twice. A sound is allowed when its loudest moment above 7.2 kHz is at least 48 dB below its loudest moment.

## Evening notes

`holley/even.py`: loudness is A-weighted energy over the first second. Tone is the level of the overtones around ten harmonic
numbers, so notes are compared overtone by overtone. A robust cubic curve across the keys gives the trend for each. A
minimum-phase filter removes 80% of a note's tone difference, then gain removes its loudness difference. Each velocity layer has its
own curve. The values are stored in the recipe (`even_db`, `even_tone`) and applied before looping.

## Drum kits and Rhythm Sets

`holley/drums.py` recognises names and assigns keys. `holley/patch/rhythm.py` builds and reads Rhythm Sets.

| Item | Value | Source |
| --- | --- | --- |
| Temporary, USER 1, USER 2 | `02 09 00 00`, `10 40 00 00`, `10 41 00 00` | XP-30 Owner's Manual |
| Notes | Keys 35 to 98 at offsets `23 00` to `62 00`, 58 bytes each; name 12 bytes | XP-30 Owner's Manual |
| Order of the 58 values | As in table 1-4-2 | JV-1080 manual, public transcription. Its two printed examples are reproduced in the tests |
| Channel | Part 10 is always the drum part, set to channel 10 at the factory | XP-30 Owner's Manual |

Each drum is its own card wave with root C4, and the Rhythm Set plays it at C4. Assumed, not confirmed on hardware: C4 means the
wave's own pitch, and long no-sustain envelope stages let the wave ring to its end.

## Project file

`project.json` gained `settings.profile` and, on combined sounds, `layer`. Projects from 0.3.0 open unchanged.

A sound's recipe may hold `fx`: the equalizer and up to eight ordered effects. Older projects open unchanged. Racks are validated on load:
unknown effects and broken numbers are refused, out-of-range numbers are pulled in.

`settings.fx_all` (added in 0.14.0) links the racks of an instrument. Racks are still stored per sound, so exports and card builds need no
special case. `Project.mates` finds the linked sounds and `Project.odd_effects` finds the ones that differ. `rooted` stays per sound. Without the
setting, a project opens linked unless an instrument already holds different racks.

## Report for Claude

`holley/feedback.py` writes ZIP files with `report.json` and the untouched originals. For each sound it stores what the current code decides without
the user's loop, root and type (`app_chose`), what the project holds (`user_has`), the differences, the rating and the note. No paths are stored.
`python -m holley.feedback report.zip [more parts]` imports the recordings again, reruns every decision and lists those that changed. Use it before
and after a change to loop, pitch or type detection. Assets gained `rating` and `note`; older projects open unrated.

## Dry effects

The rack runs after trim, gain, fades, resampling and evening, and before loops, so loops are always built and checked on the processed sound.
Card builds run the same rack at 32 kHz mono. An inactive rack returns the same array, not a copy. Dither uses a fixed seed derived from the effect
and its position. The layer feature uses each side's processed sound, so Wave A and Wave B have their own racks, and the printed result can
have a third one.

### What is known about the chips, and what is a design choice

| Type | Found in published sources | Chosen by us |
| --- | --- | --- |
| 3320 | Four separate stages plus a resonance amplifier, usable as low, high, band and all-pass [1]. Passband distortion about 0.1 %, mostly second harmonic, on a clone's data sheet as quoted by another project [2] | Resonance curve, clipping knee, overload in the feedback path |
| 3328 | 24 dB low-pass. Level against resonance can be tailored [3]. The 12 dB to none range comes from the handoff document | Distortion (none published that we could read), resonance curve, 50 % default |
| 3350 | Two separate two-pole filters. Exponential frequency and Q. One input holds the passband steady, another holds the peak steady. Read from a poor scan [4] | Overload at the input only |
| 3372 | 24 dB low-pass, constant loudness as resonance changes, no feedback inside the stages [5] | 90 % low-end compensation; distortion taken from the 3379 |
| 3396 | Four identical stages in a loop. Measurements of a Matrix-1000 follow the ideal formula once a resonance-dependent gain is removed [6] | Gain law and distortion taken from the 3379: the passband falls 6 dB instead of 12, and 360 mV peak to peak gives 1 % distortion [7] |

The data sheets for the 3328, 3372 and 3396 were found only as scans without readable text, so their numbers were not checked directly. Do not
describe these filters as exact chip emulations.

1. electricdruid.net, reconfigurable filters and CEM3320 designs. 2. github.com/wiz4rd-de/PolySub issue 26 (search summary only; the page could
not be opened). 3. Electric Druid and Super Synthesis product pages. 4. sandsoftwaresound.net, CEM3350 scan. 5. Erica Synths AS3372E and
everything2 summaries of the CEM3372 sheet. 6. ob1000.blogspot.com, July 2012. 7. buchty.net, CEM3378/3379 data sheet.

### JD-990 style effects

`fx/jd.py`. From Roland's manual for the SH-4d effect "JD-Multi", which recreates the JD-800 group A effects (static.roland.com): the seven type names and
one-line characters, Drive and Level 0-100, six bands at 250, 500, 1000, 2000, 4000 and 8000 Hz with +/-15 dB, width 1-5, Sens and Mix 0-100, and for the phaser Manual 50 Hz-15 kHz,
Rate 0.1-10 Hz, Depth, Resonance and Mix 0-100. The phaser uses four all-pass stages, up to 3 octaves each way; both are our choice. That width 1 is
wide and 5 narrow comes from one user article (donsolaris.com). Roland does not publish the curves, filters or Q values, so those are our own design,
judged against the descriptions and not against a JD-990.

### Filter math

Trapezoidal one-pole stages in a zero-delay loop. Clean and still: closed-form poles, run as second-order sections. Moving or driven: solved for
every sample. One unknown per sample has one root, and Newton's method approaches it from one side. Driven mode runs at 4 times the
rate by default. The displayed cutoff is the -3 dB point at the current resonance, relative to the low end. Full scale is mapped so that a sine at
-6 dBFS gives about 1 % distortion in the 3372 and 3396 types.

### Limits

- Pitch effects are a phase vocoder with locked peaks and restarts at attacks. Long shifts of complex sounds can smear.
- Driven filters are slower: five seconds of 44.1 kHz mono sound took about 0.6 seconds on the build machine.
- A loop fails the check when a moving cutoff is more than half an octave out of line at the return. The blend before the loop start counts too.

## Not built

Spectral morphing and WAV-only chorus, reverb and delay. See
[STATUS.md](STATUS.md).
