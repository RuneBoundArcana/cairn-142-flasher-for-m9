// Page logic. Files never leave this computer: everything runs in the browser.
import * as fw from "./patcher.js";
import { md5 } from "./md5.js";
import { ESPLoader, Transport } from "./vendor/esptool-js.bundle.js";

const $ = (id) => document.getElementById(id);
let port = null, firmware = null, kind = null, jpeg = null, imageFile = null, busy = false;

function say(text) {
  $("log").textContent += text + "\n";
  $("log").scrollTop = $("log").scrollHeight;
}

function setBusy(value) {
  busy = value;
  for (const id of ["connect", "flash", "test", "save", "firmware", "image", "fit"]) $(id).disabled = value;
}

// Draw the picture at 320x240, then find the best JPEG quality that fits.
async function encodeJpeg(file, mode) {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  const canvas = document.createElement("canvas");
  canvas.width = 320;
  canvas.height = 240;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "black";
  ctx.fillRect(0, 0, 320, 240);
  const pick = mode === "crop" ? Math.max : Math.min;
  const scale = pick(320 / bitmap.width, 240 / bitmap.height);
  const w = bitmap.width * scale, h = bitmap.height * scale;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(bitmap, (320 - w) / 2, (240 - h) / 2, w, h);
  let low = 10, high = 95, best = null;
  while (low <= high) {
    const quality = (low + high) >> 1;
    const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", quality / 100));
    if (blob.size <= fw.JPEG_MAX) {
      best = new Uint8Array(await blob.arrayBuffer());
      low = quality + 1;
    } else {
      high = quality - 1;
    }
  }
  if (!best) throw new Error("This picture is too detailed to fit; try a simpler one.");
  fw.checkJpeg(best);
  return best;
}

function preview(bytes) {
  URL.revokeObjectURL($("preview").src);
  $("preview").src = URL.createObjectURL(new Blob([bytes], { type: "image/jpeg" }));
}

async function loadFirmware() {
  firmware = kind = null;
  const file = $("firmware").files[0];
  if (!file) return;
  try {
    const data = new Uint8Array(await file.arrayBuffer());
    kind = await fw.identify(data);
    firmware = data;
    say(`Firmware accepted (${kind}).`);
    if (!imageFile && kind === "patched") preview(fw.extractJpeg(data));
  } catch (error) {
    $("firmware").value = ""; // do not show a file that will not be used
    say(`${error.message} File ignored.`);
  }
}

let pick = 0; // only the newest picture choice may update the page

function clearPreview() {
  URL.revokeObjectURL($("preview").src);
  $("preview").removeAttribute("src");
  if (kind === "patched") preview(fw.extractJpeg(firmware));
}

async function loadImage() {
  const mine = ++pick;
  jpeg = null;
  clearPreview();
  imageFile = $("image").files[0] || null;
  if (!imageFile) return;
  try {
    const result = await encodeJpeg(imageFile, $("fit").value);
    if (mine !== pick) return; // a newer choice replaced this one
    jpeg = result;
    preview(jpeg);
    say(`Picture ready: ${jpeg.length} bytes.`);
  } catch (error) {
    if (mine !== pick) return;
    imageFile = null;
    $("image").value = "";
    say(error.message);
  }
}

// The exact bytes to flash or download.
async function build() {
  if (!firmware) throw new Error("Choose a firmware file to save a .bin.");
  if (imageFile && !jpeg) throw new Error("The picture is still loading; try again.");
  if (jpeg) return fw.embedJpeg(firmware, jpeg);
  if (kind === "stock") throw new Error("Choose a splash picture first.");
  return firmware;
}

function download(bytes, name) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([bytes]));
  link.download = name;
  link.click();
}

async function save() {
  try {
    download(await build(), "cairn142-custom-update.bin");
    say("Saved. For Wi-Fi: open the device's web page, Firmware / OTA Update, upload it.");
  } catch (error) {
    say(error.message);
  }
}

async function connect() {
  try {
    port = await navigator.serial.requestPort(); // the browser shows a port list
    say("Device selected.");
  } catch {
    say("No device selected.");
  }
}

// The library's "hard_reset" only releases the reset line, so pulse it ourselves:
// DTR off, reset on, wait 100 ms, reset off.
const restart = (loader) => loader.after("custom_reset", undefined, "D0|R1|W100|R0");

// Read the device to find the active slot, then write only that slot.
async function flash(dryRun) {
  if (busy) return;
  if (!port) return say("Press Connect and choose the M9 first.");
  setBusy(true);
  // previous: this device's firmware, kept only for this one attempt
  let transport = null, loader = null, writing = false, previous = null;
  let data;
  try {
    // With no file chosen, the device's own firmware is used as the base.
    if (imageFile && !jpeg) throw new Error("The picture is still loading; try again.");
    if (!firmware && !jpeg && !dryRun) throw new Error("Choose a splash picture first.");
    data = firmware ? await build() : null; // file problems need no BOOT/RESET advice
  } catch (error) {
    setBusy(false);
    return say(error.message);
  }
  try {
    if (!dryRun && !confirm("Write this firmware to the device? Do not unplug it.")) return;
    transport = new Transport(port, false);
    const terminal = { clean() {}, writeLine: say, write() {} };
    loader = new ESPLoader({ transport, baudrate: 921600, terminal });
    await loader.main();
    if (loader.chip.CHIP_NAME !== "ESP32-S3") throw new Error(`Wrong chip: ${loader.chip.CHIP_NAME}`);

    const parts = fw.parsePartitionTable(await loader.readFlash(0x8000, 0xc00));
    const ota = parts.find((p) => p.kind === 1 && p.subtype === 0);
    const otadata = ota ? await loader.readFlash(ota.offset, ota.size) : new Uint8Array();
    const slot = fw.activeAppSlot(parts, otadata);
    say(`Active slot: ${slot.label} at 0x${slot.offset.toString(16)}`);
    if ((data ? data.length : fw.FIRMWARE_SIZE) > slot.size) throw new Error("The firmware is larger than the active slot.");

    if (!data && jpeg) {
      say("Reading the firmware on the device (about a minute)...");
      const current = await loader.readFlash(slot.offset, fw.FIRMWARE_SIZE);
      try {
        data = await fw.embedJpeg(current, jpeg);
        previous = current;
      } catch (error) {
        throw new Error(`Device firmware not recognised (${error.message}) Choose a file instead`);
      }
    }

    if (dryRun) {
      say("Connection test passed. Nothing was written.");
    } else {
      writing = true;
      await loader.writeFlash({
        fileArray: [{ data, address: slot.offset }],
        flashMode: "keep", flashFreq: "keep", flashSize: "keep",
        eraseAll: false, compress: true,
        reportProgress: (_, done, total) => { $("progress").value = done / total; },
        calculateMD5Hash: md5,
      });
      writing = false;
      say("Flash complete. The device is restarting.");
    }
    // The write is already verified; a failed restart is not a failed flash.
    await restart(loader).catch(() => say("Could not restart it; tap RESET on the M9."));
  } catch (error) {
    // Restart only if flash is untouched; after a half write, stay in the bootloader.
    if (loader && !writing) await restart(loader).catch(() => {});
    if (writing && previous) {
      // Hand the user the original, in case this page gets closed.
      download(previous, "cairn142-before-flash.bin");
      say("Downloaded this M9's previous firmware. To retry, choose that file as the firmware file.");
    }
    say(`FAILED: ${error.message}. Hold BOOT, tap RESET, release BOOT, then try again.`);
  } finally {
    if (transport) await transport.disconnect().catch(() => {});
    setBusy(false);
  }
}

$("firmware").onchange = loadFirmware;
$("image").onchange = loadImage;
$("fit").onchange = loadImage;
$("connect").onclick = connect;
$("flash").onclick = () => flash(false);
$("test").onclick = () => flash(true);
$("save").onclick = save;
window.onbeforeunload = () => (busy ? "Flashing in progress" : undefined);
if (!("serial" in navigator)) {
  say("This browser cannot use USB. Use Chrome or Edge on a computer. Saving a .bin still works.");
}
