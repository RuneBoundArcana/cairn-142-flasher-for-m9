import struct

import pytest

from m9flasher import core, device
from test_core import BUILDS, needs_builds

@pytest.fixture(autouse=True)
def private_backup(monkeypatch, tmp_path):
    monkeypatch.setattr(device, "BACKUP", tmp_path / "b" / "backup.bin")


TABLE = b"".join(
    struct.pack("<2sBBII16sI", b"\xaa\x50", kind, sub, off, size, label, 0)
    for kind, sub, off, size, label in (
        (1, 0, 0xE000, 0x2000, b"otadata"),
        (0, 0x10, 0x10000, 0x640000, b"app0"),
        (0, 0x11, 0x650000, 0x640000, b"app1"),
    )) + b"\xff" * 64


def otadata(*seqs, state=0xFFFFFFFF):
    out = bytearray(b"\xff" * 0x2000)
    for i, seq in enumerate(seqs):
        if seq:
            struct.pack_into("<I20sII", out, i * 0x1000, seq, b"\xff" * 20,
                             state, device.ota_crc(seq))
    return bytes(out)


def test_crc_matches_esp_idf():
    assert device.ota_crc(1) == 0x4743989A


@pytest.mark.parametrize("data,label", [
    (otadata(), "app0"),
    (otadata(1), "app0"),
    (otadata(1, 2), "app1"),
    (otadata(3, 2), "app0"),
    (otadata(None, 2), "app1"),
])
def test_active_slot(data, label):
    parts = device.parse_partition_table(TABLE)
    assert device.active_app_slot(parts, data).label == label


def test_aborted_entry_is_ignored():
    parts = device.parse_partition_table(TABLE)
    assert device.active_app_slot(parts, otadata(None, 2, state=4)).label == "app0"


def test_blank_table_is_refused():
    with pytest.raises(device.DeviceError):
        device.parse_partition_table(b"\xff" * 0xC00)


def test_flash_writes_only_the_active_slot(monkeypatch):
    """esptool is replaced by a fake device, so no hardware is touched."""
    flash_map = {0x8000: TABLE, 0xE000: otadata(1, 2)}
    writes = []

    def fake(log, port, baud, after, *command):
        if command[0] == "read-flash":
            addr, size = int(command[1], 16), int(command[2], 16)
            open(command[3], "wb").write(flash_map[addr][:size].ljust(size, b"\xff"))
        elif command[0] == "write-flash":
            writes.append(int(command[1], 16))

    monkeypatch.setattr(device, "_esptool", fake)
    monkeypatch.setattr(core, "identify", lambda data: "patched")
    device.flash("FAKE", b"x" * 100, log=str, dry_run=True)
    assert writes == []
    device.flash("FAKE", b"x" * 100, log=str)
    assert writes == [0x650000]
    with pytest.raises(device.DeviceError):
        device.flash("FAKE", b"x" * 0x640001, log=str)
    assert writes == [0x650000]


def test_print_can_be_the_log(monkeypatch, capsys):
    """Regression: esptool output routed to print() used to recurse forever."""
    import esptool

    monkeypatch.setattr(esptool, "main", lambda args: print("from esptool"))
    device._esptool(print, "FAKE", 115200, "no-reset", "chip-id")
    assert capsys.readouterr().out == "from esptool\n"


def test_pending_verify_entry_is_ignored():
    parts = device.parse_partition_table(TABLE)
    assert device.active_app_slot(parts, otadata(None, 2, state=1)).label == "app0"


def test_failure_before_writing_restarts_the_device(monkeypatch):
    calls = []

    def fake(log, port, baud, after, *command):
        calls.append((command[0], after))
        if command[0] == "read-flash":
            open(command[3], "wb").write(b"\xff" * 0xC00)

    monkeypatch.setattr(device, "_esptool", fake)
    with pytest.raises(device.DeviceError):
        device.flash("FAKE", log=str, dry_run=True)
    assert calls[-1] == ("chip-id", "hard-reset")


@needs_builds
def test_reads_base_from_device_and_writes_exact_build(monkeypatch):
    one, two = (p.read_bytes() for p in BUILDS)
    flash_map = {0x8000: TABLE, 0xE000: otadata(1), 0x10000: one}
    written = []

    def fake(log, port, baud, after, *command):
        if command[0] == "read-flash":
            addr, size = int(command[1], 16), int(command[2], 16)
            open(command[3], "wb").write(flash_map[addr][:size].ljust(size, b"\xff"))
        elif command[0] == "write-flash":
            written.append(open(command[2], "rb").read())

    monkeypatch.setattr(device, "_esptool", fake)
    device.flash("FAKE", log=str, jpeg=core.extract_jpeg(two))
    assert written == [two]
    flash_map[0x10000] = bytes(len(one))  # unknown firmware on the device
    with pytest.raises(core.FirmwareError):
        device.flash("FAKE", log=str, jpeg=core.extract_jpeg(two))
    assert written == [two]


@needs_builds
def test_interrupted_write_is_retried_only_with_the_chosen_backup(monkeypatch):
    one, two = (p.read_bytes() for p in BUILDS)
    flash_map = {0x8000: TABLE, 0xE000: otadata(1), 0x10000: one}
    fail = [True]
    written = []

    def fake(log, port, baud, after, *command):
        if command[0] == "read-flash":
            addr, size = int(command[1], 16), int(command[2], 16)
            open(command[3], "wb").write(flash_map[addr][:size].ljust(size, b"\xff"))
        elif command[0] == "write-flash":
            if fail and fail.pop():
                flash_map[0x10000] = bytes(len(one))  # half-written slot
                raise device.DeviceError("unplugged")
            written.append(open(command[2], "rb").read())

    monkeypatch.setattr(device, "_esptool", fake)
    jpeg = core.extract_jpeg(two)
    with pytest.raises(device.DeviceError):
        device.flash("FAKE", log=str, jpeg=jpeg)
    # the saved copy is never applied by itself (it could be another M9's)
    with pytest.raises(core.FirmwareError):
        device.flash("FAKE", log=str, jpeg=jpeg)
    assert written == []
    device.flash("FAKE", device.BACKUP.read_bytes(), log=str, jpeg=jpeg)
    assert written == [two]
