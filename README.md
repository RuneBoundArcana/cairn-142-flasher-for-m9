<div align="center">

<img src="web/logo.webp" alt="Runebound Arcana" width="180">

# Cairn 142 Flasher for M9

**Put your own full-screen boot splash on an Elecrow ThinkNode M9
running MeshCore Cairn 142 (2026-12-11).**

Choose the port, pick a picture, press **Flash**.

</div>

<div align="center">

**[Open it in your browser](https://runeboundarcana.github.io/cairn-142-flasher-for-m9/)**
(Chrome or Edge) &nbsp;·&nbsp;
**[Download for Windows](https://github.com/RuneBoundArcana/cairn-142-flasher-for-m9/releases/latest)**

</div>

## What it does

It replaces the small boot icon on a ThinkNode M9 with your own 320x240
picture, then writes the result to the device over USB (or saves a file for
Wi-Fi). It edits the existing firmware in place; nothing is rebuilt from source,
and your settings and identity key stay where they are.

## Why it was written

Cairn 142 can use custom wallpapers from the SD card, but its boot splash is
compiled into the firmware with no setting to change it. Patching it by hand
means finding exact offsets, fitting a JPEG into a 12,210-byte slot, fixing
checksums and flashing from a command line. This project turns that into:
choose a port, pick a picture, press Flash.

## Who wrote it

Created by **Loki** of **Runebound Arcana** alongside Claude Code, from Loki's
notes on the Cairn 142 boot splash patch.

This is an independent project. It is not affiliated with or endorsed by
Elecrow, MeshCore or the authors of Cairn.

## Screenshots

| Web page | Windows app |
|---|---|
| ![Web page](docs/web.jpg) | ![Windows app](docs/windows.png) |

## Quick start (Windows)

1. Download this project and double-click `run-windows.bat`.
   The first run installs what it needs (Python 3.11 or newer must be installed).
2. Plug the M9 in with a USB-C **data** cable.
3. Pick the port and choose a picture.
4. Press **Test connection**, then **Flash**.

If it will not connect: hold BOOT, tap RESET, release BOOT, press Refresh and
pick the port again.

## Ways to use it

| Way | How |
|---|---|
| Windows window | `run-windows.bat` |
| Windows .exe (no Python needed to run it) | build with `build-exe.bat`, then `dist\Cairn142FlasherM9.exe` |
| Web page on your computer | `run-windows.bat web`, in Chrome or Edge |
| Web page, hosted | serve the `web` folder from any HTTPS host |
| Command line (also macOS and Linux) | `python -m m9flasher --help` |
| Wi-Fi | **Save .bin**, then upload it on the M9's Firmware / OTA Update page |

## Firmware files

No firmware is included. By default the app reads the firmware already on your
M9 and changes only the splash. It accepts stock Cairn 142 or a build made by
this patch; anything else is refused.

You only need a file to save a `.bin` for Wi-Fi, or if the device's firmware is
not recognised. Use `MeshCore-ThinkNodeM9-Cairn142-2026-12-11-update.bin`, not
a `-full.bin`.

## Command line

    pip install -r requirements.txt
    python -m m9flasher ports
    python -m m9flasher flash --port COM5 --image me.png --dry-run
    python -m m9flasher flash --port COM5 --image me.png
    python -m m9flasher build stock.bin --image me.png --out custom.bin

## Pictures

Any common picture format works. It is resized to 320x240 (**Fit** keeps the
whole picture with black bars, **Fill** crops it) and saved as a JPEG of at most
12,210 bytes. Very busy pictures lose some detail.

## What is changed in the firmware

| # | File offset | Change |
|---|---|---|
| 1 | `0x0f25c0` | stock icon replaced by your JPEG |
| 2 | `0x2265d0` | About screen no longer draws the old icon |
| 3 | `0x2739e4` | JPEG length |
| 4 | `0x273a08` | pointer to the built-in JPEG decoder |
| 5 | `0x287045` | splash animation switched off |
| 6 | `0x287547` | boot screen draws the JPEG |
| 7 | `0x40e8ef` | checksum and SHA-256 recalculated |

These offsets are only right for Cairn 142, which is why every file is
identified by its hash before anything is written.

## Safety

- Only the app slot the M9 currently boots from is written.
- The bootloader, partition table, otadata, settings and identity key are never written.
- A copy of the firmware read from the device is saved to
  `m9flasher-backup` in your home folder before writing (the web page downloads
  it if a write fails). If a write is interrupted, choose that file as the
  firmware file and flash again, on the same M9.

## Project layout

| Path | What it is |
|---|---|
| `m9flasher/core.py` | the patch, fully commented |
| `m9flasher/device.py` | USB flashing |
| `m9flasher/gui.py`, `cli.py` | Windows window and command line |
| `web/` | browser version |
| `tests/` | automated tests |

## Tests

    python -m pytest -q
    node tests/web_parity.mjs <folder with two patched builds>

Tests that need real firmware are skipped unless `M9_FIRMWARE_DIR` points at a
folder holding two patched builds.

## Credits

- [esptool-js](https://github.com/espressif/esptool-js) 0.7.1 by Espressif (Apache-2.0), in `web/vendor/`
- Cinzel Decorative by Natanael Gama (SIL Open Font License), in `web/fonts/`

## Licence

Copyright (C) 2026 Runebound Arcana.

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 2 of the licence, or (at your option) any later version. It comes with no warranty. The full text is in [LICENSE](LICENSE).

The bundled pieces keep their own licences: esptool (GPL-2.0-or-later), esptool-js (Apache-2.0) and the Cinzel Decorative font (SIL Open Font License). Apache-2.0 is compatible with GPL version 3 but not version 2, so the web version, which includes esptool-js, is distributed under version 3 or later.
