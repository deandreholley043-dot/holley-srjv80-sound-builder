# Holley SR-JV80 Sound Builder

Offline desktop app for preparing samples for Roland SR-JV80 expansion boards. Version 0.15.0 adds sound ratings and a report for Claude.

## What works now

- Import WAV (8/16/24/32-bit, float) and SFZ. Originals are copied, fingerprinted and never changed.
- Pitch, level and spectrum analysis; automatic sound-type guess you can override.
- Smart Loop: ranked suggestions, pass/fail checks, manual markers, crossfade, batch mode, ten loop styles.
- Trim, gain, fades, DC removal, polarity, mono conversion, 8-96 kHz conversion, undo/redo.
- Playable keyboard (mouse, computer keys, MIDI input) for Original, Processed, Final WAV and Instrument.
- Key and velocity mapping, drum kits, and WAV and SFZ export with a manifest.
- SR-JV80 card images: space used and free, full read-back checks, a report, and playback of the decoded card.

- Four-tone patch editor: four panels side by side, draggable envelopes, mute, solo, copy, and editing several tones at once.
- MIDI: identify the synth, get and back up patches, live edit, and write to USER memory after a confirmation and backup.
- Combine two sounds into one new WAV for the card.
- Dry effects: equalizer, 27 effects, JD-990 style Distortion, Phaser, Spectrum and Enhancer, 8-bit and 12-bit color and five Curtis-derived filters, in any order, with presets. **Apply effects to all** keeps every sound of an instrument the same.
- New drum kit: recognises drums by name, puts them on General MIDI keys, and exports a Rhythm Set for channel 10.
- Stereo instruments: left and right as two card waves and two panned tones, recommended only where the sides really differ.
- Save space: stores dark sounds at half rate, for half the space. Only sounds that measure dark enough can be chosen.
- Even out: corrects notes whose volume or tone sticks out, and warns about wide key gaps.
- New piano: finds the pitch, loops each note, maps the keys and makes velocity layers in one step.
- SYX import and export, as single patches or a USER bank.
- Report for Claude: rate your sounds and save one file with the app's decisions, your changes and the recordings. The app sends nothing.
- One-click package: BIN, SYX, dry WAV, SFZ, CSV map, editable project and a report with installation steps.

**Card images pass every software check but have not been tested on a synthesizer yet.** See [docs/CARD_FORMAT.md](docs/CARD_FORMAT.md).

Not built yet: morphing, and WAV-only chorus, reverb and delay.
See the [user guide](docs/USER_GUIDE.md), [engineering specification](docs/ENGINEERING.md), [test report](docs/TEST_REPORT.md), and [docs/STATUS.md](docs/STATUS.md) for every requirement.

## Get the Windows app

On GitHub, open **Actions**, choose the latest green **Build and test** run, and download **windows-x64**.
It holds `Holley_SRJV80_Sound_Builder_Windows_x64.exe`, its checksum and its self-test report. The app is not
code-signed yet, so Windows SmartScreen may ask you to confirm the first launch.

To build it on your own PC instead, install 64-bit Python 3.12 and run this in PowerShell from this folder:

    powershell -ExecutionPolicy Bypass -File build\build_windows.ps1

## Run from source

    py -3.12 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements-build.txt
    .venv\Scripts\python -m holley
    .venv\Scripts\python -m pytest

## Keys

| Key | Action |
| --- | --- |
| Z to M, and Q to P | Play two octaves (black keys on the rows above) |
| F8 | Keyboard on or off |
| Esc | Stop all notes |
| Ctrl+I, Ctrl+Z, Ctrl+Y | Import, undo, redo |

## Where things are

| Folder | Contents |
| --- | --- |
| `holley/` | App code: `wavio`, `analysis`, `smartloop`, `loopstyles`, `recipe`, `project`, `sfz`, `engine` |
| `holley/card/` | Card images: `encode` and `image` write, `reader` checks |
| `holley/fx/` | Dry effects: `catalog` lists them, `filters`, `color`, `level` and `pitch` do the work |
| `holley/patch/`, `holley/midi/` | Patches, synth models, SysEx and the MIDI link |
| `holley/ui/` | Interface only; no audio processing |
| `tests/` | Automated tests |
| `build/` | Packaging scripts for the three systems |

License: GNU GPL version 3. Not affiliated with Roland.
