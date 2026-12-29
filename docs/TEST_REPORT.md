# Test report, version 0.4.0 (2026-12-29)

184 automated tests pass on Linux with Python 3.12. **No physical synthesizer, MIDI interface or expansion card was used.**

| Requirement | Result | How |
| --- | --- | --- |
| Edit each tone alone | Pass | Changing one tone leaves every other byte of the patch unchanged |
| Edit several tones together | Pass | Only selected tones change; one undo restores them |
| MIDI send and receive | Pass, simulated | A simulated XP-30 rejects long, fast or badly formed packets |
| Wave selection | Pass | Card, internal, built-in board and other board waves |
| Patch import and export | Pass | Single patches and banks return byte for byte |
| Parameters against documentation | Pass | One-off comparison, not part of the 184 tests: 634 patch fields match across three independent transcriptions of Roland's tables |
| Existing patch data preserved | Pass | Opening every page with every setting visible changes nothing. Out-of-range patches are refused |
| Checksums | Pass | Includes examples printed in Roland's manuals |
| USER memory protected | Pass, simulated | No USER byte changes without confirmation, during live edit, or with Exclusive Protect on |
| Combined WAV to card | Pass | Printed WAV was built into a BIN and verified by the separate reader |
| Existing features | Pass | All earlier tests still run |
| Linux AppImage | Built, self-test passed | Ubuntu 24.04 |
| Windows EXE | NOT BUILT | Needs the GitHub repository |
| macOS DMG | NOT BUILT | Needs the GitHub repository |
| Patches heard on hardware | NOT TESTED | |
| Card in a real synthesizer | NOT TESTED | |

## First hardware test, in a safe order

1. Synth, **Identify**.
2. **Back up USER patches**, all 128. Keep that file.
3. **Get the current patch**, then compare a few values with the XP-30's screen.
4. **Hear this patch now** with an internal wave. Nothing is stored.
5. **Live edit**: move the cutoff of one tone.
6. Only then try **Write to USER memory** on one patch you do not need.
