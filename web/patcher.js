// Browser copy of m9flasher/core.py and the pure parts of device.py.
// Every change made to the firmware is listed here; see core.py for the story.
// tests/web_parity.mjs checks that both copies produce identical bytes.

export const FIRMWARE_SIZE = 4253968;
export const STOCK_SHA256 = "4f7a000cc31ccc86af2145237bab07c53a82236c34e42d29937e1dac42f28618";
// Hash of any patched build with the per-image regions zeroed.
export const PATCHED_TEMPLATE_SHA256 = "6e6d82dd5422c2840be5e228c4e8b1f6fb5da4d8a3ab6cb8801fc10ef0975267";

export const JPEG_SLOT = 0x0f25c0;      // CHANGE 1: old icon pixels, now our JPEG
export const JPEG_MAX = 12210;
export const JPEG_LEN_OFF = 0x2739e4;   // CHANGE 3: JPEG byte length
const CHECKSUM_OFF = 0x40e8ef;          // CHANGE 7: XOR checksum ...
const SHA_OFF = 0x40e8f0;               //           ... and SHA-256

const hex = (s) => Uint8Array.from(s.match(/../g), (b) => parseInt(b, 16));

// Fixed code edits: [name, file offset, stock bytes, patched bytes]
export const CODE_PATCHES = [
  // CHANGE 2: About screen no longer draws the old icon (its bytes are JPEG now).
  ["About-screen icon call -> nop", 0x2265d0, "e5d0dc", "f02000"],
  // CHANGE 4: boot screen's function pointer now targets the JPEG decoder.
  ["decoder pointer -> decode_image_to_lgfx", 0x273a08, "783105", "80fc04"],
  // CHANGE 5: the splash animation returns at once, leaving the picture alone.
  ["SplashScreen::tick -> return", 0x287045, "4222", "1df0"],
  // CHANGE 6: the boot screen decodes the JPEG at (0, 0).
  ["SplashScreen::draw -> draw JPEG", 0x287547,
    "420266564400ad0225a1ff30b32020a220e5b6ffe57eff4174ad9293b17814",
    "8293b2a6380f4ba3b126b1c124b10c0d812cb1e008004174ad61f7ae46e700"],
];

const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

export async function sha256(data) {
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

// ESP32-S3 integrity: 0xEF XOR all segment bytes, then SHA-256 of the file.
async function checksums(data) {
  if (data[0] !== 0xe9) throw new Error("Not an ESP32 image (bad magic byte).");
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  let value = 0xef, off = 24;
  for (let s = 0; s < data[1]; s++) {
    const length = view.getUint32(off + 4, true);
    for (let i = off + 8; i < off + 8 + length; i++) value ^= data[i];
    off += 8 + length;
  }
  const body = data.slice(0, SHA_OFF);
  body[CHECKSUM_OFF] = value;
  return [value, new Uint8Array(await crypto.subtle.digest("SHA-256", body))];
}

export async function identify(data) {
  if (data.length !== FIRMWARE_SIZE) {
    throw new Error("Wrong file size. Choose the Cairn 142 update.bin, not a -full.bin.");
  }
  if ((await sha256(data)) === STOCK_SHA256) return "stock";
  const blank = data.slice();
  blank.fill(0, JPEG_SLOT, JPEG_SLOT + JPEG_MAX);
  blank.fill(0, JPEG_LEN_OFF, JPEG_LEN_OFF + 4);
  blank.fill(0, CHECKSUM_OFF, SHA_OFF + 32);
  if ((await sha256(blank)) === PATCHED_TEMPLATE_SHA256) {
    const [value, digest] = await checksums(data);
    if (data[CHECKSUM_OFF] !== value || !same(data.subarray(SHA_OFF, SHA_OFF + 32), digest)) {
      throw new Error("Checksum or SHA-256 is wrong; the file is damaged.");
    }
    return "patched";
  }
  throw new Error("Not Cairn 142 (2026-12-11) stock or a build made from it. Refused.");
}

export function checkJpeg(jpeg) {
  let baseline = false;
  for (let i = 0; i < jpeg.length - 1; i++) {
    if (jpeg[i] === 0xff && jpeg[i + 1] === 0xc0) baseline = true;
  }
  if (jpeg[0] !== 0xff || jpeg[1] !== 0xd8 || !baseline) throw new Error("Splash image must be a baseline JPEG.");
  if (jpeg.length > JPEG_MAX) throw new Error(`JPEG is ${jpeg.length} bytes; the limit is ${JPEG_MAX}.`);
}

export function extractJpeg(data) {
  const length = new DataView(data.buffer, data.byteOffset).getUint32(JPEG_LEN_OFF, true);
  if (!length || length > JPEG_MAX) throw new Error("No splash JPEG in this file.");
  return data.slice(JPEG_SLOT, JPEG_SLOT + length);
}

export async function embedJpeg(base, jpeg) {
  const kind = await identify(base);
  checkJpeg(jpeg);
  const out = base.slice();
  if (kind === "stock") {
    for (const [name, off, before, after] of CODE_PATCHES) {
      if (!same(out.subarray(off, off + before.length / 2), hex(before))) {
        throw new Error(`Unexpected bytes at 0x${off.toString(16)} (${name}).`);
      }
      out.set(hex(after), off);
    }
  }
  out.fill(0, JPEG_SLOT, JPEG_SLOT + JPEG_MAX);   // CHANGE 1
  out.set(jpeg, JPEG_SLOT);
  new DataView(out.buffer).setUint32(JPEG_LEN_OFF, jpeg.length, true); // CHANGE 3
  const [value, digest] = await checksums(out);   // CHANGE 7
  out[CHECKSUM_OFF] = value;
  out.set(digest, SHA_OFF);
  // Final guard: apart from the picture, this must be a known-good build.
  const blank = out.slice();
  blank.fill(0, JPEG_SLOT, JPEG_SLOT + JPEG_MAX);
  blank.fill(0, JPEG_LEN_OFF, JPEG_LEN_OFF + 4);
  blank.fill(0, CHECKSUM_OFF, SHA_OFF + 32);
  if ((await sha256(blank)) !== PATCHED_TEMPLATE_SHA256) {
    throw new Error("The patched result is not the expected build; refused.");
  }
  return out;
}

// ---------------------------------------------------------------- partitions

export function parsePartitionTable(raw) {
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const parts = [];
  for (let off = 0; off + 32 <= raw.length; off += 32) {
    if (raw[off] !== 0xaa || raw[off + 1] !== 0x50) break;
    const label = String.fromCharCode(...raw.subarray(off + 12, off + 28)).split("\0")[0];
    parts.push({ kind: raw[off + 2], subtype: raw[off + 3],
      offset: view.getUint32(off + 4, true), size: view.getUint32(off + 8, true), label });
  }
  if (!parts.length) throw new Error("No partition table found; is this an M9 running MeshCore?");
  return parts;
}

function crc32(bytes) {
  // Matches zlib.crc32(bytes, 0xFFFFFFFF), which ESP-IDF uses for otadata.
  let c = 0;
  for (const b of bytes) {
    c ^= b;
    for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ 0xedb88320 : c >>> 1;
  }
  return (c ^ 0xffffffff) >>> 0;
}

// The app partition the bootloader will start (same rules as device.py).
export function activeAppSlot(parts, otadata) {
  const slots = parts.filter((p) => p.kind === 0 && p.subtype >= 0x10 && p.subtype <= 0x1f)
    .sort((a, b) => a.subtype - b.subtype);
  let best = 0;
  for (const base of [0, 0x1000]) {
    if (otadata.length < base + 32 || !slots.length) continue;
    const view = new DataView(otadata.buffer, otadata.byteOffset + base, 32);
    const seq = view.getUint32(0, true), state = view.getUint32(24, true);
    if (seq && seq !== 0xffffffff && state !== 1 && state !== 3 && state !== 4 &&
        view.getUint32(28, true) === crc32(otadata.subarray(base, base + 4))) {
      best = Math.max(best, seq);
    }
  }
  if (best) return slots[(best - 1) % slots.length];
  const slot = parts.find((p) => p.kind === 0 && p.subtype === 0) || slots[0];
  if (!slot) throw new Error("No application partition found.");
  return slot;
}
