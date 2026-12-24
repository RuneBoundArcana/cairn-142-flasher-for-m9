import io
import os
from pathlib import Path

import pytest
from PIL import Image

from m9flasher import core

FIRMWARE = Path(os.environ.get("M9_FIRMWARE_DIR", "no-such-folder"))


def _patched_builds():
    """Any two different patched builds in M9_FIRMWARE_DIR."""
    found = []
    for path in sorted(FIRMWARE.glob("*.bin")):
        try:
            data = path.read_bytes()
            if core.identify(data) == "patched" and data not in [p.read_bytes() for p in found]:
                found.append(path)
        except core.FirmwareError:
            continue
    return found[:2]


BUILDS = _patched_builds()
needs_builds = pytest.mark.skipif(len(BUILDS) < 2, reason="set M9_FIRMWARE_DIR")


def picture(tmp_path, size=(1000, 500), mode="RGB", noise=False):
    img = Image.effect_noise(size, 100).convert(mode) if noise else Image.new(mode, size, "red")
    path = tmp_path / "in.png"
    img.save(path)
    return path


@pytest.mark.parametrize("fit", ["pad", "crop"])
def test_jpeg_is_small_baseline_320x240(tmp_path, fit):
    jpeg, _ = core.encode_jpeg(picture(tmp_path), fit)
    core.check_jpeg(jpeg)
    img = Image.open(io.BytesIO(jpeg))
    assert img.size == (320, 240) and not img.info.get("progressive")


def test_noisy_picture_fits_or_is_refused(tmp_path):
    try:
        jpeg, _ = core.encode_jpeg(picture(tmp_path, noise=True))
    except core.FirmwareError:
        return
    assert len(jpeg) <= core.JPEG_MAX


def test_rejects_wrong_files():
    with pytest.raises(core.FirmwareError):
        core.identify(b"nope")
    with pytest.raises(core.FirmwareError):
        core.identify(bytes(core.FIRMWARE_SIZE))


@needs_builds
def test_rebuilding_one_build_from_the_other_is_byte_exact():
    one, two = (p.read_bytes() for p in BUILDS)
    assert core.embed_jpeg(one, core.extract_jpeg(two)) == two
    assert core.embed_jpeg(two, core.extract_jpeg(one)) == one


@needs_builds
def test_damaged_build_is_refused():
    data = bytearray(BUILDS[0].read_bytes())
    data[core.JPEG_SLOT + 100] ^= 1
    with pytest.raises(core.FirmwareError):
        core.identify(bytes(data))


def test_sixteen_bit_grey_keeps_its_shade(tmp_path):
    path = tmp_path / "grey.png"
    Image.new("I;16", (320, 240), 16000).save(path)
    jpeg, _ = core.encode_jpeg(path)
    assert 55 < Image.open(io.BytesIO(jpeg)).convert("L").getpixel((160, 120)) < 70


def test_non_picture_is_a_clean_error(tmp_path):
    path = tmp_path / "text.png"
    path.write_text("not a picture")
    with pytest.raises(core.FirmwareError):
        core.encode_jpeg(path)
