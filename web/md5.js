// MD5 (RFC 1321). The flasher compares this with the chip's own MD5 of what
// was written. Browsers have no built-in MD5.
const S = [7,12,17,22,5,9,14,20,4,11,16,23,6,10,15,21];
const K = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 2 ** 32) >>> 0);

export function md5(data) {
  const size = (((data.length + 8) >> 6) + 1) << 6;
  const buf = new Uint8Array(size);
  buf.set(data);
  buf[data.length] = 0x80;
  const view = new DataView(buf.buffer);
  view.setUint32(size - 8, (data.length * 8) >>> 0, true);
  view.setUint32(size - 4, Math.floor(data.length / 2 ** 29), true);
  let h = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476];
  for (let off = 0; off < size; off += 64) {
    let [a, b, c, d] = h;
    for (let i = 0; i < 64; i++) {
      const round = i >> 4;
      const f = round === 0 ? (b & c) | (~b & d) : round === 1 ? (d & b) | (~d & c)
        : round === 2 ? b ^ c ^ d : c ^ (b | ~d);
      const g = [i, 5 * i + 1, 3 * i + 5, 7 * i][round] % 16;
      const x = (a + f + K[i] + view.getUint32(off + g * 4, true)) | 0;
      const r = S[round * 4 + (i % 4)];
      [a, d, c, b] = [d, c, b, (b + ((x << r) | (x >>> (32 - r)))) | 0];
    }
    h = [(h[0] + a) | 0, (h[1] + b) | 0, (h[2] + c) | 0, (h[3] + d) | 0];
  }
  return h.map((w) => [0, 8, 16, 24].map((s) => ((w >>> s) & 255).toString(16).padStart(2, "0")).join("")).join("");
}
