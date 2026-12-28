# Third-party components

The app itself is GPL-3.0-or-later (see `LICENSE`). It bundles:

| Component | Version | License |
| --- | --- | --- |
| Python | 3.12 | PSF-2.0 |
| Qt 6 / PySide6 Essentials, Shiboken6 | 6.12.1 | LGPL-3.0 (also offered under GPL and commercial terms) |
| NumPy | 2.6.0 | BSD-3-Clause and others listed in its package |
| SciPy | 1.18.1 | BSD-3-Clause and others listed in its package |
| python-sounddevice | 0.5.6 | MIT |
| PortAudio | from sounddevice (Windows, macOS) or the build system (Linux) | MIT |
| python-rtmidi / RtMidi | 1.5.8 | MIT |
| CFFI, pycparser | build-resolved | MIT, BSD-3-Clause |
| PyInstaller bootloader | 6.22.3 | GPL-2.0 with an exception allowing any app license |

No Roland samples, firmware or ROM data are included. All demo sounds are synthesized by `holley/tones.py`.

## Card format

`holley/card/image.py` uses header constants, table layouts and the scrambling permutation from
[PythonBlue/SRJV](https://github.com/PythonBlue/SRJV) (GPL-3.0, commit 8aba263), which credits hackyourlife for scrambling.
The matching-exponent rule and level ceiling follow findings published in [chab/SRJV](https://github.com/chab/SRJV) (GPL-3.0).
The packed patch record in `holley/patch/cardtable.py` follows PythonBlue's `Import2080.py`. Effect names and ranges in
`holley/patch/efx.py` come from [mpc-plugin-xp08](https://github.com/eldontyrellcorp/mpc-plugin-xp08) (MIT, copyright 2026
eldontyrellcorp; license text in `licenses/mpc-plugin-xp08.txt`).
`tests/upstream/descramble.py` is PythonBlue's file, used only in tests. Nuked-SC55 (GPL-2.0) was read for reference;
no code was taken from it.
