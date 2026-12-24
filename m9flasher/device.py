"""Find the M9 on USB and write a firmware image to the slot it boots from.

Safety rules:
  * only the active application slot is written,
  * the bootloader, partition table, otadata and NVS (your identity key,
    contacts and settings) are only ever read, never written,
  * the whole flash is never erased.
"""

import contextlib
import struct
import sys
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from serial.tools import list_ports as serial_ports

from m9flasher import core

# The firmware read off a device is copied here before writing. If a write is
# interrupted, the user picks this file to retry. It is never used on its own:
# it might belong to a different M9.
BACKUP = Path.home() / "m9flasher-backup" / "cairn142-before-flash.bin"

CHIP = "esp32s3"
ESPRESSIF_VID = 0x303A        # USB vendor id of the ESP32-S3's native USB
TABLE_ADDR, TABLE_SIZE = 0x8000, 0xC00
APP, DATA, OTADATA = 0x00, 0x01, 0x00  # partition type / subtype numbers


class DeviceError(RuntimeError):
    """The device cannot be flashed safely."""


@dataclass
class Partition:
    kind: int
    subtype: int
    offset: int
    size: int
    label: str


def list_ports() -> list[tuple[str, str, bool]]:
    """Serial ports as (name, description, is_usb), Espressif devices first.

    Bluetooth and motherboard ports have no USB vendor id, so callers must not
    pre-select them.
    """
    ports = sorted(serial_ports.comports(),
                   key=lambda p: (p.vid != ESPRESSIF_VID, p.device))
    return [(p.device, p.description or "serial port", p.vid is not None) for p in ports]


def parse_partition_table(raw: bytes) -> list[Partition]:
    """Parse ESP-IDF's table: 32-byte records that start with AA 50."""
    parts = []
    for off in range(0, len(raw) - 31, 32):
        if raw[off:off + 2] != b"\xaa\x50":
            break  # end of table (MD5 record or blank flash)
        _, kind, subtype, offset, size, label, _flags = struct.unpack_from(
            "<2sBBII16sI", raw, off)
        parts.append(Partition(kind, subtype, offset, size,
                               label.rstrip(b"\x00").decode("ascii", "replace")))
    if not parts:
        raise DeviceError("No partition table found; is this an M9 running MeshCore?")
    return parts


def ota_crc(seq: int) -> int:
    """CRC that ESP-IDF stores next to each otadata sequence number."""
    return zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF)


def active_app_slot(parts: list[Partition], otadata: bytes) -> Partition:
    """Return the app partition the bootloader will start.

    otadata has two 32-byte records, one per 4 KB sector. The valid record
    with the highest sequence number wins: slot = (seq - 1) % slot_count.
    """
    slots = sorted((p for p in parts if p.kind == APP and 0x10 <= p.subtype <= 0x1F),
                   key=lambda p: p.subtype)
    best = 0
    for base in (0, 0x1000):
        record = otadata[base:base + 32]
        if len(record) < 32 or not slots:
            continue
        seq = struct.unpack_from("<I", record, 0)[0]
        state, crc = struct.unpack_from("<II", record, 24)
        # 1 = pending verify (abandoned next boot), 3 = invalid, 4 = aborted
        if seq not in (0, 0xFFFFFFFF) and crc == ota_crc(seq) and state not in (1, 3, 4):
            best = max(best, seq)
    if best:
        return slots[(best - 1) % len(slots)]
    # Nothing selected yet: the bootloader uses factory, else the first slot.
    factory = [p for p in parts if p.kind == APP and p.subtype == 0]
    if factory or slots:
        return (factory or slots)[0]
    raise DeviceError("No application partition found.")


class _Log:
    """File-like object that forwards esptool's output to a callback."""

    def __init__(self, sink):
        self.sink = sink
        self.real = sys.stdout  # where print() went before we redirected it

    def write(self, text):
        if text.strip():
            # The sink may itself be print(); point it back at the real
            # stdout or it would call this method forever.
            with contextlib.redirect_stdout(self.real):
                self.sink(text.strip())
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


def _esptool(log, port: str, baud: int, after: str, *command: str) -> None:
    import esptool  # imported late so the patcher works without it

    args = ["--chip", CHIP, "--port", port, "--baud", str(baud),
            "--after", after, *command]
    sink = _Log(log)
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            esptool.main(args)
    except SystemExit as exc:
        if exc.code:
            raise DeviceError(f"esptool failed (exit {exc.code})") from exc
    except Exception as exc:
        raise DeviceError(f"{exc}") from exc


def flash(port: str, firmware: bytes | None = None, log=print,
          baud: int = 921600, dry_run: bool = False,
          jpeg: bytes | None = None) -> Partition:
    """Write to the active app slot. Returns that partition.

    firmware: a base file. When None, the firmware already on the device is
        read back and used as the base, so only a picture is needed.
    jpeg: new splash from core.encode_jpeg, or None to keep the base's own.
    With dry_run=True the device is read but nothing is written.
    """
    if firmware is not None:
        kind = core.identify(firmware)  # refuse bad files before connecting
        if jpeg is not None:
            firmware = core.embed_jpeg(firmware, jpeg)
        elif kind == "stock":
            raise core.FirmwareError("That is stock firmware; choose a picture too.")
    elif jpeg is None and not dry_run:
        raise core.FirmwareError("Choose a picture (or a firmware file) first.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)

        def read(addr, size, name):
            target = tmp / name
            # no-reset keeps the chip in its bootloader for the next step
            _esptool(log, port, baud, "no-reset",
                     "read-flash", hex(addr), hex(size), str(target))
            return target.read_bytes()

        try:
            log("Reading partition table...")
            parts = parse_partition_table(read(TABLE_ADDR, TABLE_SIZE, "table.bin"))
            ota = next((p for p in parts if p.kind == DATA and p.subtype == OTADATA), None)
            otadata = read(ota.offset, ota.size, "otadata.bin") if ota else b""
            slot = active_app_slot(parts, otadata)
            log(f"Active slot: {slot.label} at {slot.offset:#x} ({slot.size:,} bytes)")
            if (len(firmware) if firmware else core.FIRMWARE_SIZE) > slot.size:
                raise DeviceError("The firmware is larger than the active slot.")
            if firmware is None and jpeg is not None:
                log("Reading the firmware on the device (about a minute)...")
                current = read(slot.offset, core.FIRMWARE_SIZE, "current.bin")
                try:
                    firmware = core.embed_jpeg(current, jpeg)
                    if not dry_run:
                        BACKUP.parent.mkdir(exist_ok=True)
                        BACKUP.write_bytes(current)
                        log(f"Saved the current firmware to {BACKUP}")
                except core.FirmwareError as exc:
                    raise core.FirmwareError(
                        f"The firmware on the device was not recognised. {exc} "
                        "Choose a Cairn 142 update.bin file instead. If a write to "
                        f"THIS device was interrupted, choose {BACKUP}.") from exc
        except Exception:
            # Nothing has been written, so restart the device rather than
            # leave it sitting in the bootloader with a blank screen.
            with contextlib.suppress(Exception):
                _esptool(log, port, baud, "hard-reset", "chip-id")
            raise

        if dry_run:
            log("Dry run: nothing was written.")
            _esptool(log, port, baud, "hard-reset", "chip-id")  # restart the device
            return slot

        image = tmp / "firmware.bin"
        image.write_bytes(firmware)
        log("Writing firmware. Do not unplug the device...")
        # esptool verifies the written data against an MD5 from the chip.
        _esptool(log, port, baud, "hard-reset",
                 "write-flash", hex(slot.offset), str(image))
        log("Done. The device is restarting.")
        return slot
