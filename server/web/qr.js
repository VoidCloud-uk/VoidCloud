// Makes a QR code: qr("text") gives an <svg>. Byte mode, error correction level L, versions 1 to 40.
const ECC = [0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30];
const BLOCKS = [0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25];
const raw = v => { let n = (16 * v + 128) * v + 64; if (v > 1) { const a = Math.floor(v / 7) + 2; n -= (25 * a - 10) * a - 55; if (v > 6) n -= 36; } return n; };
const mul = (x, y) => { let z = 0; for (let i = 7; i >= 0; i--) { z = (z << 1) ^ ((z >>> 7) * 0x11d); z ^= ((y >>> i) & 1) * x; } return z; };
function rest(data, n) {
  const div = Array(n).fill(0); div[n - 1] = 1; for (let i = 0, root = 1; i < n; i++, root = mul(root, 2)) for (let j = 0; j < n; j++) { div[j] = mul(div[j], root); if (j + 1 < n) div[j] ^= div[j + 1]; }
  const out = Array(n).fill(0); for (const b of data) { const f = b ^ out.shift(); out.push(0); div.forEach((c, i) => out[i] ^= mul(c, f)); } return out;
}
export function matrix(text) {
  const bytes = [...new TextEncoder().encode(text)]; let v = 1; const room = v => (raw(v) >> 3) - ECC[v] * BLOCKS[v];
  while (v <= 40 && 4 + (v < 10 ? 8 : 16) + bytes.length * 8 > room(v) * 8) v++; if (v > 40) throw Error("That is too long for a QR code");
  const bits = [], put = (x, n) => { for (let i = n - 1; i >= 0; i--) bits.push((x >>> i) & 1); }; put(4, 4); put(bytes.length, v < 10 ? 8 : 16); bytes.forEach(b => put(b, 8)); put(0, Math.min(4, room(v) * 8 - bits.length)); put(0, -bits.length & 7);
  const data = []; for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2)); for (let p = 0xec; data.length < room(v); p ^= 0xec ^ 0x11) data.push(p);
  const total = raw(v) >> 3, nb = BLOCKS[v], short = nb - total % nb, len = Math.floor(total / nb), blocks = []; let at = 0;
  for (let i = 0; i < nb; i++) { const d = data.slice(at, at += len - ECC[v] + (i < short ? 0 : 1)); blocks.push({ d, e: rest(d, ECC[v]) }); }
  const all = []; for (let i = 0; i <= len - ECC[v]; i++) for (const b of blocks) if (i < b.d.length) all.push(b.d[i]); for (let i = 0; i < ECC[v]; i++) for (const b of blocks) all.push(b.e[i]);
  const N = v * 4 + 17, m = Array.from({ length: N }, () => Array(N).fill(0)), fixed = m.map(r => r.slice()), set = (x, y, on) => { if (x >= 0 && y >= 0 && x < N && y < N) { m[y][x] = on ? 1 : 0; fixed[y][x] = 1; } };
  for (let i = 0; i < N; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  for (const [cx, cy] of [[3, 3], [N - 4, 3], [3, N - 4]]) for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) { const r = Math.max(Math.abs(dx), Math.abs(dy)); set(cx + dx, cy + dy, r !== 2 && r !== 4); }
  if (v > 1) { const n = Math.floor(v / 7) + 2, step = Math.floor((v * 8 + n * 3 + 5) / (n * 4 - 4)) * 2, pos = [6]; for (let p = N - 7; pos.length < n; p -= step) pos.splice(1, 0, p);
    pos.forEach((x, i) => pos.forEach((y, j) => { if ((i === 0 && j === 0) || (i === 0 && j === n - 1) || (i === n - 1 && j === 0)) return; for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(x + dx, y + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1); })); }
  const format = mask => { const d = 8 | mask; let r = d; for (let i = 0; i < 10; i++) r = (r << 1) ^ ((r >>> 9) * 0x537); const f = ((d << 10) | r) ^ 0x5412, b = i => (f >>> i) & 1; for (let i = 0; i <= 5; i++) set(8, i, b(i)); set(8, 7, b(6)); set(8, 8, b(7)); set(7, 8, b(8)); for (let i = 9; i < 15; i++) set(14 - i, 8, b(i)); for (let i = 0; i < 8; i++) set(N - 1 - i, 8, b(i)); for (let i = 8; i < 15; i++) set(8, N - 15 + i, b(i)); set(8, N - 8, 1); };
  format(0); if (v >= 7) { let r = v; for (let i = 0; i < 12; i++) r = (r << 1) ^ ((r >>> 11) * 0x1f25); const f = (v << 12) | r; for (let i = 0; i < 18; i++) { const a = N - 11 + i % 3, b = Math.floor(i / 3); set(a, b, (f >>> i) & 1); set(b, a, (f >>> i) & 1); } }
  let k = 0; for (let right = N - 1; right >= 1; right -= 2) { if (right === 6) right = 5; for (let i = 0; i < N; i++) for (let j = 0; j < 2; j++) { const x = right - j, y = (right + 1) & 2 ? i : N - 1 - i; if (!fixed[y][x] && k < all.length * 8) { m[y][x] = (all[k >>> 3] >>> (7 - (k & 7))) & 1; k++; } } }
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) if (!fixed[y][x] && (x + y) % 2 === 0) m[y][x] ^= 1;  // mask 0
  return m;
}
export function qr(text) {
  const m = matrix(text), n = m.length + 8, NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path"), b = document.createElementNS(NS, "rect");
  s.setAttribute("viewBox", `0 0 ${n} ${n}`); s.setAttribute("class", "qr"); s.setAttribute("role", "img"); s.setAttribute("aria-label", "QR code"); b.setAttribute("width", n); b.setAttribute("height", n); b.setAttribute("fill", "#fff");
  p.setAttribute("fill", "#000"); p.setAttribute("shape-rendering", "crispEdges"); p.setAttribute("d", m.flatMap((r, y) => r.map((on, x) => on ? `M${x + 4} ${y + 4}h1v1h-1z` : "")).join("")); s.append(b, p); return s;
}
