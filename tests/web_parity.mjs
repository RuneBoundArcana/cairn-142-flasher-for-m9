// Run: node tests/web_parity.mjs <folder with two patched builds>
import assert from "node:assert";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import * as fw from "../web/patcher.js";
import { md5 } from "../web/md5.js";

for (const n of [0, 1, 55, 56, 63, 64, 65, 100000]) {
  const data = Uint8Array.from({ length: n }, (_, i) => i * 31);
  assert.equal(md5(data), createHash("md5").update(data).digest("hex"));
}
const found = [];
for (const name of readdirSync(process.argv[2]).filter((n) => n.endsWith(".bin")).sort()) {
  const data = new Uint8Array(readFileSync(`${process.argv[2]}/${name}`));
  if ((await fw.identify(data).catch(() => null)) === "patched") found.push(data);
}
const [one, two] = found;
assert.ok(two, "need two patched builds");
assert.deepEqual(await fw.embedJpeg(one, fw.extractJpeg(two)), two);
assert.deepEqual(await fw.embedJpeg(two, fw.extractJpeg(one)), one);
await assert.rejects(fw.identify(new Uint8Array(fw.FIRMWARE_SIZE)));
console.log("web parity OK");
