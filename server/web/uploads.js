import { work, wait, api, q, el, note, upload, bytes, button, popup, act } from "/ui.js";
const BIG = 8e6, last = p => p.split("/").at(-1);
// --- uploads: kept outside the page, so they carry on while you look around ---
export const sending = { files: 0, sent: 0, size: 0, bytes: 0, started: 0, running: 0, waiting: 0, stop: null, failed: [] };
addEventListener("beforeunload", e => { if (sending.running) e.preventDefault(); });
// The bar at the bottom of the page. It stays while you look around.
const showBar = () => work("Uploading", async step => { const s = sending; while (s.running) { const done = s.sent + s.failed.length; step(s.bytes / (s.size || 1), s.waiting ? "The line was cut. The upload carries on when the box answers" : `Uploading ${s.files > 1 ? `${Math.min(done + 1, s.files)} of ${s.files} files` : "1 file"}, ${bytes(s.bytes / Math.max(.5, (Date.now() - s.started) / 1000))}/s`); await wait(400); } }, () => sending.stop.abort());
// Wi-Fi drops, phones sleep and boxes restart. The box keeps what arrived, so an upload carries on where it was cut.
async function patient(j, add, s) {
  const part = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join(""), total = j.file.size, where = { path: j.path, parents: 1, part }; let at = 0, best = 0, tries = 0;
  for (;;) {
    try { return await upload("/files" + q({ ...where, overwrite: j.replace ? 1 : 0, spare: j.spare ? 1 : 0, modified: Math.floor((j.file.lastModified || 0) / 1000), at, total }), at ? j.file.slice(at) : j.file, n => { if (at + n > best) { best = at + n; tries = 0; } add(at + Math.min(n, total - at)); }, s.stop.signal); }
    catch (e) { if (s.stop.signal.aborted || !(e.lost || e.message.includes("start again")) || ++tries > 12) throw e; if (!e.lost) best = 0; }
    s.waiting++;
    try {
      for (;;) {
        await wait(Math.min(20000, 700 * 2 ** tries)); if (s.stop.signal.aborted) throw Error("Cancelled");
        try { const h = await api("GET", "/files/half" + q(where)); if (h.saved) return; at = h.at; break; } catch (e) { if (!e.lost || ++tries > 12) throw e; }
      }
    } finally { s.waiting--; }
  }
}
function unsent(failed) {
  const again = button("Try again", () => { close(); sendAll(failed.map(f => f.job)); }, "main"), close = popup(failed.length === 1 ? "1 file did not upload" : `${failed.length} files did not upload`, el("div", {}, ...failed.slice(0, 100).map(f => el("div", { className: "item" }, el("div", { className: "name" }, last(f.job.path), el("div", { className: "dim small", textContent: f.why }))))), [again]);
}
export async function sendAll(jobs) {
  const s = sending; if (!s.running++) Object.assign(s, { files: 0, sent: 0, size: 0, bytes: 0, started: Date.now(), waiting: 0, stop: new AbortController(), failed: [] });
  const first = s.running === 1; s.files += jobs.length; for (const j of jobs) s.size += j.file.size;
  if (first) showBar();
  const one = async j => {
    if (s.stop.signal.aborted) return; let seen = 0; const add = n => { s.bytes += n - seen; seen = n; };
    try { await patient(j, add, s); s.sent++; } catch (e) { if (!s.stop.signal.aborted) s.failed.push({ job: j, why: e.message }); }
    add(j.file.size);
  };
  // Small files go four at a time, which saves waiting. Big ones go one by one, which suits a hard drive.
  const small = jobs.filter(j => j.file.size < BIG), next = async () => { while (small.length) await one(small.shift()); };
  try { await Promise.all([next(), next(), next(), next()]); for (const j of jobs) if (j.file.size >= BIG) await one(j); }
  finally {
    if (!--s.running) { const secs = (Date.now() - s.started) / 1000; s.failed.length ? unsent(s.failed) : note(s.stop.signal.aborted ? `Stopped. ${s.sent} of ${s.files} files were uploaded.` : `Uploaded ${s.sent} ${s.sent === 1 ? "file" : "files"}` + (s.size > 2e7 ? ` at ${bytes(s.size / secs)}/s` : "")); }
    dispatchEvent(new Event("uploaded"));
  }
}
// Everything in a drop, folders included, as [{ file, path }]
export async function dropped(items) {
  const out = [], roots = [...items].filter(i => i.kind === "file").map(i => i.webkitGetAsEntry?.() || i.getAsFile());
  const walk = async (e, at) => {
    if (e instanceof File) return out.push({ file: e, path: e.name });
    if (e.isFile) return out.push({ file: await new Promise((a, b) => e.file(a, b)), path: at + e.name });
    const r = e.createReader(); for (let some; (some = await new Promise((a, b) => r.readEntries(a, b))).length;) for (const x of some) await walk(x, at + e.name + "/");
  };
  for (const r of roots) if (r) await walk(r, ""); return out;
}


// The Add button for photos, videos and music. files: what was dropped, if anything. What is already there is left out.
const FOLDERS = { photos: ["Photos", "image/*"], video: ["Videos", "video/*"], music: ["Music", "audio/*"] };
export function addMedia(kind, files) {
  const [folder, accept] = FOLDERS[kind], input = el("input", { type: "file", multiple: true, accept, hidden: true }); let place = "mine";
  const send = async list => {
    const to = `${place}/${folder}`; let have = []; try { have = (await api("GET", "/files" + q({ path: to }))).entries; } catch {}
    const there = new Set(have.map(e => e.name + "|" + e.size)), fresh = list.filter(j => !there.has(last(j.path) + "|" + j.file.size)); if (list.length > fresh.length) note(`${list.length - fresh.length} ${list.length - fresh.length === 1 ? "was" : "were"} already there`);
    if (fresh.length) sendAll(fresh.map(j => ({ file: j.file, path: `${to}/${j.path}`, spare: true })));
  };
  const choose = where => async () => { place = where; if (files) { close(); await send(files); } else input.click(); };
  const pick = (title, about, where) => { const b = el("button", { type: "button", className: "choice" }, el("strong", { textContent: title }), el("span", { className: "dim small", textContent: about })); b.onclick = act(b, choose(where)); return b; };
  input.onchange = act(null, async () => { const l = [...input.files].map(file => ({ file, path: file.name })); close(); if (l.length) await send(l); });
  const close = popup(`Add ${folder.toLowerCase()}`, el("div", { className: "gap" }, el("p", { textContent: "Who can see them?" }), pick("Only me", "Goes to My files", "mine"), pick("Everyone with an account", "Goes to Shared", "shared"), input)); close.box.classList.add("small-popup");
}
