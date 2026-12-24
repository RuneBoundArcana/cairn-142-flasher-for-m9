"""Firmware patching for MeshCore Cairn 142 (2026-12-11) on the ThinkNode M9.

Everything this project changes inside the firmware is defined in this file
(and mirrored in web/patcher.js for the browser version).

The stock firmware draws a small boot icon that is compiled into the binary.
We replace it with a full-screen 320x240 JPEG without rebuilding Cairn:

  * the JPEG is stored where the old icon pixels were,
  * a few machine instructions are changed so the boot screen decodes it,
  * the ESP32-S3 checksum and SHA-256 are recalculated so the chip boots it.

All offsets are FILE offsets into `...Cairn142-2026-12-11-update.bin` and are
wrong for any other release, so every input is identified by hash first.
"""

import hashlib
import io
import struct

from PIL import Image, ImageOps

# ---------------------------------------------------------------- identity

FIRMWARE_SIZE = 4_253_968

# SHA-256 of the untouched official update.bin.
STOCK_SHA256 = "4f7a000cc31ccc86af2145237bab07c53a82236c34e42d29937e1dac42f28618"

# SHA-256 of an already-patched build with the three per-image regions zeroed
# (JPEG slot, JPEG length, checksum trailer). Every build made by this project
# matches it, so a previous build can be reused as the base for a new image.
PATCHED_TEMPLATE_SHA256 = "6e6d82dd5422c2840be5e228c4e8b1f6fb5da4d8a3ab6cb8801fc10ef0975267"

# ---------------------------------------------------------------- patch map

# CHANGE 1: the splash image. This was the stock icon plus its alpha bitmap.
# It now holds our JPEG, zero-padded to the end of the slot.
JPEG_SLOT = 0x0F25C0
JPEG_MAX = 12_210

# CHANGE 3: a constant the boot code loads, now the exact JPEG byte length.
JPEG_LEN_OFF = 0x2739E4

# CHECKSUM: 1 byte of XOR, then 32 bytes of SHA-256 (CHANGE 7).
CHECKSUM_OFF = 0x40E8EF
SHA_OFF = 0x40E8F0

# CHANGES 2, 4, 5, 6: fixed code edits, identical for every image.
# (name, file offset, stock bytes, patched bytes)
CODE_PATCHES = (
    # The About screen drew the old icon. Its slot now holds JPEG data, which
    # would show as noise, so the call becomes a "do nothing" instruction.
    ("About-screen icon call -> nop", 0x2265D0,
     bytes.fromhex("e5d0dc"), bytes.fromhex("f02000")),
    # Function pointer used by the boot screen, repointed to Cairn's built-in
    # JPEG decoder, decode_image_to_lgfx at 0x4204fc80.
    ("decoder pointer -> decode_image_to_lgfx", 0x273A08,
     bytes.fromhex("783105"), bytes.fromhex("80fc04")),
    # SplashScreen::tick animates the boot screen. Return immediately so it
    # never paints over the picture.
    ("SplashScreen::tick -> return", 0x287045,
     bytes.fromhex("4222"), bytes.fromhex("1df0")),
    # SplashScreen::draw now decodes the JPEG to the display at (0, 0)
    # instead of drawing the centred icon and text.
    ("SplashScreen::draw -> draw JPEG", 0x287547,
     bytes.fromhex("420266564400ad0225a1ff30b32020a220e5b6ffe57eff4174ad9293b17814"),
     bytes.fromhex("8293b2a6380f4ba3b126b1c124b10c0d812cb1e008004174ad61f7ae46e700")),
)


class FirmwareError(ValueError):
    """The firmware or image cannot be used safely."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _template_hash(data: bytes) -> str:
    """Hash with the per-image regions blanked (see PATCHED_TEMPLATE_SHA256)."""
    blank = bytearray(data)
    for start, end in ((JPEG_SLOT, JPEG_SLOT + JPEG_MAX),
                       (JPEG_LEN_OFF, JPEG_LEN_OFF + 4),
                       (CHECKSUM_OFF, SHA_OFF + 32)):
        blank[start:end] = bytes(end - start)
    return sha256(bytes(blank))


def identify(data: bytes) -> str:
    """Return "stock" or "patched"; raise FirmwareError for anything else."""
    if len(data) != FIRMWARE_SIZE:
        raise FirmwareError(
            f"Wrong file size ({len(data):,} bytes). Expected the Cairn 142 "
            f"update.bin of {FIRMWARE_SIZE:,} bytes (not a -full.bin).")
    if sha256(data) == STOCK_SHA256:
        return "stock"
    if _template_hash(data) == PATCHED_TEMPLATE_SHA256:
        # The template ignores the trailer, so check it separately.
        verify_integrity(data)
        return "patched"
    raise FirmwareError(
        "This is not Cairn 142 (2026-12-11) stock, or a build made from it. "
        "The patch offsets would corrupt it, so it was refused.")


def _checksums(data) -> tuple[int, bytes]:
    """ESP32-S3 image integrity values.

    The checksum is 0xEF XOR every byte of every segment. The header is 24
    bytes; each segment is (load address, length, data).
    """
    if data[0] != 0xE9:
        raise FirmwareError("Not an ESP32 image (bad magic byte).")
    value, off = 0xEF, 24
    for _ in range(data[1]):
        _addr, length = struct.unpack_from("<II", data, off)
        for byte in data[off + 8: off + 8 + length]:
            value ^= byte
        off += 8 + length
    body = bytearray(data[:SHA_OFF])
    body[CHECKSUM_OFF] = value  # the SHA covers the new checksum byte
    return value, hashlib.sha256(body).digest()


def verify_integrity(data: bytes) -> None:
    value, digest = _checksums(data)
    if data[CHECKSUM_OFF] != value or data[SHA_OFF:SHA_OFF + 32] != digest:
        raise FirmwareError("Checksum or SHA-256 is wrong; the file is damaged.")


def check_jpeg(jpeg: bytes) -> None:
    """The on-device decoder only reads baseline JPEG that fits the slot."""
    if not jpeg.startswith(b"\xff\xd8") or b"\xff\xc0" not in jpeg:
        raise FirmwareError("Splash image must be a baseline JPEG.")
    if len(jpeg) > JPEG_MAX:
        raise FirmwareError(f"JPEG is {len(jpeg)} bytes; the limit is {JPEG_MAX}.")


def encode_jpeg(source, fit: str = "pad") -> tuple[bytes, int]:
    """Turn any picture into a 320x240 baseline JPEG that fits the slot.

    fit="pad" keeps the whole picture with black bars; fit="crop" fills the
    screen. Returns (jpeg, quality), using the highest quality that fits.
    """
    try:
        img = ImageOps.exif_transpose(Image.open(source))  # honour phone rotation
        if img.mode.startswith("I"):  # 16-bit grey would otherwise clip to white
            img = img.convert("I").point(lambda v: v * (1 / 256)).convert("L")
        img = img.convert("RGBA")
    except Exception as exc:  # not a picture, truncated, or absurdly large
        raise FirmwareError(f"Cannot read that picture: {exc}") from exc
    flat = Image.new("RGBA", img.size, (0, 0, 0, 255))
    img = Image.alpha_composite(flat, img).convert("RGB")  # transparency -> black
    if fit == "crop":
        img = ImageOps.fit(img, (320, 240), method=Image.Resampling.LANCZOS)
    else:
        img = ImageOps.pad(img, (320, 240), method=Image.Resampling.LANCZOS, color=(0, 0, 0))

    low, high, best = 10, 95, None
    while low <= high:  # binary search for the best quality under the limit
        quality = (low + high) // 2
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, progressive=False,
                 optimize=True, subsampling="4:2:0")
        if buf.tell() <= JPEG_MAX:
            best, low = (buf.getvalue(), quality), quality + 1
        else:
            high = quality - 1
    if best is None:
        raise FirmwareError("This picture is too detailed to fit; try a simpler one.")
    return best


def extract_jpeg(data: bytes) -> bytes:
    """Read the splash JPEG back out of a patched build."""
    length = struct.unpack_from("<I", data, JPEG_LEN_OFF)[0]
    if not 0 < length <= JPEG_MAX:
        raise FirmwareError("No splash JPEG in this file (is it stock?).")
    return bytes(data[JPEG_SLOT:JPEG_SLOT + length])


def embed_jpeg(base: bytes, jpeg: bytes) -> bytes:
    """Build patched firmware from a stock or previously patched base."""
    kind = identify(base)
    check_jpeg(jpeg)
    out = bytearray(base)

    if kind == "stock":
        for name, off, before, after in CODE_PATCHES:
            if out[off:off + len(before)] != before:
                raise FirmwareError(f"Unexpected bytes at {off:#x} ({name}).")
            out[off:off + len(after)] = after

    # CHANGE 1: image data, clearing any longer previous image first.
    out[JPEG_SLOT:JPEG_SLOT + JPEG_MAX] = jpeg.ljust(JPEG_MAX, b"\x00")
    # CHANGE 3: its exact length.
    struct.pack_into("<I", out, JPEG_LEN_OFF, len(jpeg))
    # CHANGE 7: integrity trailer.
    value, digest = _checksums(out)
    out[CHECKSUM_OFF] = value
    out[SHA_OFF:SHA_OFF + 32] = digest
    # Final guard: apart from the picture, the result must be byte-for-byte a
    # known-good patched build. A gap in the patch map is refused, not flashed.
    if _template_hash(out) != PATCHED_TEMPLATE_SHA256:
        raise FirmwareError("The patched result is not the expected build; refused.")
    return bytes(out)
