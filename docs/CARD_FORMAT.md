# SR-JV80 card format: what we rely on and why

Checked 2026-12-28. Roland has not published this format. "Agreed" means two or more independent sources match.

| Fact | Value used | Evidence |
| --- | --- | --- |
| Capacity | 8 MB in eight 1 MB blocks; 992 KB of audio per block | Agreed: PythonBlue/SRJV `FORMAT.md`, chab/SRJV, white paper section 1 |
| One sound | Must fit in one block: 992 KB, 31.7 s at 32 kHz | PythonBlue, chab |
| Encoding | 8-bit signed steps, one 4-bit exponent per 16 samples, running total | Agreed: PythonBlue, giulioz decoder, Nuked-SC55 chip emulator (a related chip) |
| Loop end | The end sample is played, then playback jumps to the start | Agreed: PythonBlue encoder, Nuked-SC55 |
| Loop closure | Steps from loop start to end must total zero | Follows from the running total; chab found it on 2,352 factory loops |
| Loop exponents | Start and end frames use the same exponent | chab: all 2,352 factory loops, and required on a real JD-990. Nuked-SC55 also holds the old exponent |
| Playback softens highs | About -1 dB at 4 kHz, -4 dB at 8 kHz, -8 to -9 dB at 12 kHz | Agreed within about 1 dB: chab's curve, Nuked-SC55 interpolation table |
| Level ceiling | 55,000 of 65,536 after that filter | chab's measurement of factory cards |
| Sample rate | 32 kHz only | Header field; other rates are converted before encoding |
| Velocity | Card waves have no velocity zones | Table layout. Layers become separate waves |
| Header, tables, scrambling | From PythonBlue/SRJV commit 8aba263 | Unscrambling cross-checked against PythonBlue's own descrambler in the tests |

## XP-30 patches

| Fact | Value used | Evidence |
| --- | --- | --- |
| SysEx | Model 6AH; common 74 bytes, four tones of 129 bytes | Roland XP-30 Owner's Manual, Parameter Address Map. Our messages reproduce three checksummed examples printed in Roland's XP-30 and JV-1080 manuals |
| Areas | Temporary patch 03 00 00 00; USER:001-128 from 11 00 00 00 | XP-30 manual |
| How a tone finds a card | Wave group type EXP plus a board ID, not a slot | XP-30 manual: built-in Session, Orchestral and Techno are IDs 9, 2 and 11, the same as SR-JV80-09, -02 and -11 |
| Where a card stores its ID | Assumed to be the digits in the header name, `CUS100` = 100 | **Inferred, not confirmed.** It is the only per-card field in the public template. The package report explains how to confirm it with one patch dump |

## Native patches on the card

Verdict: possible, included as an option, off by default, experimental.

- The table holds bit-packed 401-byte records, listed in the header block marked model 5 (JV-1080/XP). PythonBlue's importer and the
  separate mpc-plugin-xp08 project describe the same layout; we compared all 634 fields and they are identical to ours.
- mpc-plugin-xp08 reports decoding the patch tables of 21 real boards with no tone pointing at a missing wave.
- Not known: whether an XP-30 lists patches from a custom card. The SYX bank therefore stays the main copy.
- Rhythm sets on the card are not supported. Drum kits are ordinary patches.

## Why the encoder is ours

PythonBlue's current encoder does not force the loop's start and end exponents to match, and skips loop correction when
both fall in one 16-sample frame. chab's fork fixes the first. Ours guarantees both by construction and is tested on
random signals. We have not run the two toolkits side by side with ours on the same sounds.

## Hardware evidence

- chab reports testing images on a real JV-1080 and JD-990. Nobody we found reports testing a *custom* image on an XP-30.
- Our own images have not been played on any synthesizer.
- By default images contain waves but no patches. How an XP-30 treats a card with empty patch tables is unconfirmed.
- A Gearspace user reports PythonBlue's custom "Cus99" image working on the Wi-Fi card. The excerpt we could read does not say which synth.

## Programmable cards (from the sellers' pages; not tested by us)

| | Sector101 SR-JV ROMulator | Connor Zheng Wi-Fi card (HW Rev 1.2) |
| --- | --- | --- |
| Custom images | Yes | Yes |
| XP-30 listed as supported | Yes | Yes, 2 slots |
| Programmer | Separate Sector101 Programmer Unit, USB and a terminal program (Tera Term on Windows) | None. Uses the card's own Wi-Fi page in a browser |
| Watch for | The page showed it out of stock. Cards do not work with programmers RMPGM-001 to 098 | Seller calls it experimental. Turn wireless off in use |
| Page | https://www.sector101.co.uk/sr-jv-romulator.html | https://www.ddzheng.cc/?p=666 |
