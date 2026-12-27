// The storage analyser on the Storage page: what fills the drive, a map of the folders, big, old and double files.
import { toHash, api, q, el, button, act, note, panel, bytes, ago, date, empty, meter, num, item, chart } from "/ui.js";
import { remove } from "/player.js";
import { sheet, line } from "/sheet.js";
const NAMES = { photos: "Photos", videos: "Videos", music: "Music", documents: "Documents", archives: "Archives", apps: "Apps", backups: "Mac backups", trash: "Trash", other: "Other" };
const link = p => "#/files/" + p.split("/").map(toHash).join("/"), above = p => p.split("/").slice(0, -1).join("/");

// Fills a rectangle with tiles as large as their numbers, as square as possible.
function tiles(list, x, y, w, h) {
  const out = [], total = list.reduce((s, i) => s + i.size, 0) || 1; let rest = list.map(i => [i, i.size / total * w * h]);
  while (rest.length && w > 1 && h > 1) {
    const side = Math.min(w, h), worst = r => { const s = r.reduce((a, b) => a + b[1], 0), t = s / side; return Math.max(...r.map(b => { const l = b[1] / t; return Math.max(l / t, t / l); })); }; let row = [rest[0]], n = 1;
    while (n < rest.length && worst([...row, rest[n]]) <= worst(row)) row.push(rest[n++]);
    const t = row.reduce((a, b) => a + b[1], 0) / side; let at = 0; for (const [i, a] of row) { const l = a / t; out.push(w >= h ? [i, x, y + at, t, l] : [i, x + at, y, l, t]); at += l; }
    if (w >= h) { x += t; w -= t; } else { y += t; h -= t; } rest = rest.slice(n);
  }
  return out;
}

export async function analyser(view, ctx) {
  const top = el("div"), rest = el("div", { className: "panels" }), state = el("p", { className: "dim small" }), more = button("Look again", () => start("measure"), "", ""), bar = el("span", { className: "meter moving", hidden: true }, el("i")); const title = el("div", { className: "head", hidden: true }, el("h2", { textContent: "What fills the drive" }), more); let first = true, was = "", at = "", tab = "big";
  view.append(el("section", {}, title, state, bar, top, rest));
  const start = async what => { await api("POST", "/usage/" + what); await load(); };
  async function map(box, path) {
    const f = await api("GET", "/usage/folder" + q({ path })); if (!ctx.alive()) return; at = path; const parts = path ? path.split("/") : [], W = box.clientWidth || 600, H = W < 500 ? 260 : 320, some = f.items.filter(i => i.size > f.size * .002).slice(0, 40);
    const crumbs = el("div", { className: "row small" }, button("Everything", () => map(box, ""), "link"), ...parts.flatMap((p, i) => ["/", button(p === "mine" && !i ? "My files" : p === "shared" && !i ? "Shared" : p, () => map(box, parts.slice(0, i + 1).join("/")), "link")]), el("span", { className: "dim", textContent: bytes(f.size) }), path && el("a", { href: link(path), textContent: "Open in Files" }));
    const area = el("div", { className: "treemap" }); area.style.height = H + "px"; const label = i => ({ shared: "Shared", mine: "My files", apps: "Apps", trash: "Trash", timemachine: "Mac backups" }[path ? "" : i.name] || i.name.replace(/^homes\//, ""));
    for (const [i, x, y, w, h] of tiles(some, 0, 0, W, H)) {
      const go = i.folder && i.path && i.path !== path, b = el(go ? "button" : "div", { className: "area" + (i.folder ? "" : " loose"), title: `${label(i)}, ${bytes(i.size)}, ${i.files.toLocaleString()} files` }, ...(w > 58 && h > 34 ? [el("strong", { textContent: label(i) }), el("small", { textContent: bytes(i.size) })] : [])); b.ariaLabel = b.title;
      Object.assign(b.style, { left: x + "px", top: y + "px", width: Math.max(1, w - 2) + "px", height: Math.max(1, h - 2) + "px" }); b.style.setProperty("--deep", Math.round(16 + 34 * Math.sqrt(i.size / some[0].size)) + "%"); if (go) { b.type = "button"; b.onclick = act(null, () => map(box, i.path)); } area.append(b);
    }
    box.replaceChildren(crumbs, some.length ? area : empty("Nothing in here."));
  }
  function files(rows, none, draw) {
    return rows.length ? el("div", { className: "biglist" }, ...rows.slice(0, 40).map(f => item(el("a", { href: link(above(f.path)), textContent: f.path.split("/").pop() }, ), el("small", { className: "dim", textContent: f.when ? date(f.when) : "" }), num(bytes(f.size)), button("Delete", async () => { const gone = await remove([{ path: f.path, name: f.path.split("/").pop() }]); if (gone.length) { rows.splice(rows.indexOf(f), 1); draw(); } })))) : empty(none);
  }
  async function draw(u) {
    if (!u.at) { rest.replaceChildren(); top.replaceChildren(u.busy ? "" : sheet(line("chart", "What fills the drive", "See what takes up the room, and find files you have twice", button("Look", () => start("measure"))))); return; }
    const kinds = Object.keys(NAMES).filter(k => u.kinds[k]?.[0]).map(k => [k, ...u.kinds[k]]), sum = kinds.reduce((s, k) => s + k[1], 0), whole = u.total, strip = el("div", { className: "stack100", role: "img", ariaLabel: "Space by kind of file" }, ...kinds.map(([k, s]) => { const i = el("i", { className: "k-" + k, title: `${NAMES[k]}: ${bytes(s)}` }); i.style.flexGrow = s; return i; }));
    const legend = el("div", { className: "legend" }, ...kinds.map(([k, s, n]) => el("div", {}, el("i", { className: "k-" + k }), el("span", { textContent: NAMES[k] }), el("b", { textContent: bytes(s) }), el("small", { className: "dim", textContent: n === 1 ? "1 file" : n.toLocaleString() + " files" }))));
    const box = el("div", { className: "gap" }); top.replaceChildren(el("div", { className: "gap" }, el("p", {}, el("strong", { textContent: bytes(sum) }), ` of your files, ${bytes(u.free)} still free of ${bytes(whole)}`), strip, legend), el("section", {}, el("h2", { textContent: "Map of the folders" }), el("p", { className: "dim small", textContent: "The bigger the tile, the more it holds. Press one to look inside." }), box)); if (first) { first = false; const f = await api("GET", "/usage/folder?path="), big = f.items[0]; if (big?.path && big.size > f.size * .85) at = big.path; } await map(box, at).catch(() => map(box, ""));
    const past = el("div"), lists = el("div", { className: "gap" }), tabs = el("div", { className: "row" }), show = () => { tabs.replaceChildren(...[["big", "Biggest"], ["old", "Not used for a year"]].map(([k, t]) => { const b = button(t, () => { tab = k; show(); }); b.ariaPressed = String(tab === k); return b; })); lists.replaceChildren(tabs, files(u[tab], tab === "big" ? "No big files." : "Nothing big is that old.", show)); }; show();
    const twice = el("div", { className: "gap" }); rest.replaceChildren(...[panel("Big files", lists), panel("Files you have twice", twice), u.people.length > 1 && panel("By person", ...u.people.map(([n, s]) => { const m = meter(s / Math.max(1, u.people[0][1]), n); m.classList.add("grow"); return item(n, m, num(bytes(s))); })), u.past.length > 2 && panel("", past)].filter(Boolean));
    if (u.past.length > 2) { const c = chart("Space in use", v => bytes(v), 0, date); past.append(c); c.set(u.past); } await copies(twice);
  }
  async function copies(box) {
    const c = await api("GET", "/usage/copies"); if (!ctx.alive()) return; const again = button(c.at ? "Look again" : "Find them", () => start("copies"), c.at ? "" : "main");
    const show = () => box.replaceChildren(...(c.at ? [el("p", { textContent: c.groups.length ? `Removing the extra copies frees ${bytes(c.waste)}.` : "You have no file twice." }), el("div", { className: "biglist" }, ...c.groups.slice(0, 40).map(g => el("details", { className: "more" }, el("summary", {}, g.files[0].split("/").pop(), el("small", { className: "dim", textContent: ` ${g.files.length} times, ${bytes(g.size)} each` })), ...g.files.map(f => item(el("a", { href: link(above(f)), textContent: above(f).replace(/^mine/, "My files").replace(/^shared/, "Shared") }), g.files.length > 1 && button("Delete this one", async () => { if ((await remove([{ path: f, name: f.split("/").pop() }])).length) { g.files.splice(g.files.indexOf(f), 1); c.waste -= g.size; if (g.files.length < 2) c.groups.splice(c.groups.indexOf(g), 1); show(); } })))))), el("p", { className: "dim small", textContent: `Checked ${ago(c.at)}.` })] : [el("p", { className: "dim", textContent: "Looks inside files of 1 MB and more. It can take hours, and you can close this page." })]), el("div", { className: "row" }, again)); show();
  }
  async function load() {
    const u = await api("GET", "/usage"); if (!ctx.alive()) return; bar.hidden = !u.busy; title.hidden = !u.at && !u.busy; more.hidden = !u.at || !!u.busy; const known = u.part != null; bar.classList.toggle("moving", !known); bar.firstChild.style.width = known ? u.part * 100 + "%" : "";
    state.textContent = u.busy ? `${u.busy === "copies" ? "Comparing files" : "Looking"}: ${u.count.toLocaleString()} files so far${known ? `, ${Math.round(u.part * 100)}%` : ""}` : u.at ? `${u.files.toLocaleString()} files, counted ${ago(u.at)}.` : ""; const now = JSON.stringify([u.at, u.busy === "copies"]); if (now !== was && !(u.busy && was)) { was = now; await draw(u); }
  }
  await load(); ctx.every(3000, load);
}
