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

## Why the encoder is ours

PythonBlue's current encoder does not force the loop's start and end exponents to match, and skips loop correction when
both fall in one 16-sample frame. chab's fork fixes the first. Ours guarantees both by construction and is tested on
random signals. We have not run the two toolkits side by side with ours on the same sounds.

## Hardware evidence

- chab reports testing images on a real JV-1080 and JD-990. Nobody we found reports testing a *custom* image on an XP-30.
- Our own images have not been played on any synthesizer.
- Images contain waves but no patches or rhythm kits. How an XP-30 treats a card with empty patch tables is unconfirmed.

## Programmable cards (from the sellers' pages; not tested by us)

| | Sector101 SR-JV ROMulator | Connor Zheng Wi-Fi card (HW Rev 1.2) |
| --- | --- | --- |
| Custom images | Yes | Yes |
| XP-30 listed as supported | Yes | Yes, 2 slots |
| Programmer | Separate Sector101 Programmer Unit, USB and a terminal program (Tera Term on Windows) | None. Uses the card's own Wi-Fi page in a browser |
| Watch for | The page showed it out of stock. Cards do not work with programmers RMPGM-001 to 098 | Seller calls it experimental. Turn wireless off in use |
| Page | https://www.sector101.co.uk/sr-jv-romulator.html | https://www.ddzheng.cc/?p=666 |
