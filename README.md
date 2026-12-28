# Holley SR-JV80 Sound Builder

Offline desktop app for preparing samples for Roland SR-JV80 expansion boards. Version 0.3.0 adds XP-30 patches.

## What works now

- Import WAV (8/16/24/32-bit, float) and SFZ. Originals are copied, fingerprinted and never changed.
- Pitch, level and spectrum analysis; automatic sound-type guess you can override.
- Smart Loop: ranked suggestions, pass/fail checks, manual markers, crossfade, batch mode, ten loop styles.
- Trim, gain, fades, DC removal, polarity, mono conversion, 8-96 kHz conversion, undo/redo.
- Playable keyboard (mouse, computer keys, MIDI input) for Original, Processed, Final WAV and Instrument.
- Key and velocity mapping, drum kits, and WAV and SFZ export with a manifest.
- SR-JV80 card images: space used and free, full read-back checks, a report, and playback of the decoded card.

- XP-30 patches: made from your instruments, every parameter editable, exported as single patches or a USER bank (SYX).
- One-click package: BIN, SYX, dry WAV, SFZ, CSV map, editable project and a report with installation steps.

**Card images pass every software check but have not been tested on a synthesizer yet.** See [docs/CARD_FORMAT.md](docs/CARD_FORMAT.md).

Not built yet: Wave A/B layering, morphing, EQ, effects, Curtis filters.
See [docs/STATUS.md](docs/STATUS.md) for every requirement.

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
| `holley/ui/` | Interface only; no audio processing |
| `tests/` | Automated tests |
| `build/` | Packaging scripts for the three systems |

License: GNU GPL version 3. Not affiliated with Roland.
