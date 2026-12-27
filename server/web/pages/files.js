import { session, small, toHash, work, copyText, api, q, el, head, item, num, button, ask, act, note, upload, popup, meter, output, bytes, date, time, ago, empty, hold as holding } from "/ui.js";
import { icon, fileIcon, kind } from "/icons.js";
import { menu, dots } from "/menu.js";
import { kindOf, look, watch, play, cant, pictures, saveAll } from "/player.js";
import { sendAll, dropped } from "/uploads.js";
const SPACES = { mine: "My files", shared: "Shared", recent: "Recent", starred: "Starred", links: "Links", trash: "Trash" }, ICONS = { mine: "me", shared: "people", recent: "clock", starred: "star", links: "link", trash: "trash" }, SHOW = 300, DRAG = "application/x-voidcloud", PEEK = /\.(docx|odt|pptx|odp|epub|xlsx|ods|csv|tsv|zip)$/i, ZIPS = /\.(zip|tar|tgz|txz|tbz2|tar\.(gz|xz|bz2))$/i;
const link = p => "#/files/" + p.split("/").map(toHash).join("/"), up = p => p.split("/").slice(0, -1).join("/"), last = p => p.split("/").at(-1), nice = p => p.replace(/^\w+/, m => SPACES[m] || m).split("/").join(" / "), many = (n, one, more) => `${n} ${n === 1 ? one : more}`;
const save = async path => { el("a", { href: (await api("POST", "/files/link" + q({ path }))).url, download: "" }).click(); };
const before = new Map(); const spots = new Map(); let clip = null, places = null, left = ""; addEventListener("loggedout", () => { before.clear(); spots.clear(); clip = places = null; left = ""; });  // folders you already opened, to show them at once
const ibutton = (name, label, fn) => { const b = el("button", { type: "button", className: "ib", title: label, ariaLabel: label }, icon(name)); b.onclick = act(b, fn); return b; };

// The places on the left. onDrop(paths, folder, copy): something was dragged onto one of them.
function rail(at, onDrop) {
  const box = el("nav", { className: "places", ariaLabel: "Places" });
  const line = (p, text, pic, drop) => { const a = el("a", { href: link(p) }, pic, el("span", { textContent: text })); if (p === at) a.setAttribute("aria-current", "page"); if (drop && onDrop) target(a, p, onDrop); return a; };
  const draw = () => { const s = places || { stars: [], usb: [], free: 0, total: 0 }, folders = s.stars.filter(x => x.folder);
    box.replaceChildren(...["mine", "shared", "recent", "starred"].map(p => line(p, SPACES[p], icon(ICONS[p]), p === "mine" || p === "shared")),
      ...(s.usb.length ? [el("small", { textContent: "USB drives" }), ...s.usb.map(n => line("shared/" + n, n.replace(/^USB-/, ""), icon("disks"), true))] : []), ...(folders.length ? [el("small", { textContent: "Starred folders" }), ...folders.map(f => line(f.path, f.name, fileIcon("", true), true))] : []),
      el("hr"), ...["links", "trash"].map(p => line(p, SPACES[p], icon(ICONS[p]))), s.total ? el("div", { className: "space" }, meter(1 - s.free / s.total, "Disk"), el("span", { className: "dim small", textContent: bytes(s.free) + " free" })) : ""); };
  draw(); box.load = async () => { places = await api("GET", "/files/places"); draw(); }; return box;
}
// A folder that things can be dragged onto.
function target(node, path, onDrop) {
  const fits = e => e.dataTransfer.types.includes(DRAG);
  node.addEventListener("dragover", e => { if (!fits(e)) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = e.altKey ? "copy" : "move"; node.classList.add("over"); });
  node.addEventListener("dragleave", () => node.classList.remove("over"));
  node.addEventListener("drop", e => { node.classList.remove("over"); if (!fits(e)) return; e.preventDefault(); e.stopPropagation(); onDrop(JSON.parse(e.dataTransfer.getData(DRAG)), path, e.altKey); });
}

export default async function (view, ctx) {
  const space = ctx.path.split("/")[0]; if (space === "trash") return trash(view); if (space === "links") return links(view);
  const dir = SPACES[space] ? ctx.path : "mine", virtual = dir === "recent" || dir === "starred", mouse = matchMedia("(pointer: fine)").matches;
  const picked = new Set(), rows = new Map(), pics = pictures(ctx), bar = el("div", { className: "filebar" }), list = el("div", { className: "filelist" }), copies = el("div"), foot = el("span", { className: "dim small grow" }), side = el("aside", { className: "about", ariaLabel: "Details", hidden: true });
  const files = el("input", { type: "file", multiple: true, hidden: true }), folder = el("input", { type: "file", webkitdirectory: true, hidden: true }), search = el("input", { type: "search", placeholder: "Search files", ariaLabel: "Search files" }), spot = left.startsWith(dir + "/") && spots.get(dir); left = dir;
  let only = "", soft = false, entries = [], usb = false, found = null, whole = true, narrow = false, hunting = false, turn = 0, timer, shown = spot ? spot.shown : SHOW, seen = null, anchor = ""; let [by, down] = (localStorage.order || "Name,").split(",");
  const pathOf = f => f.path || [dir, f.inside, f.name].filter(Boolean).join("/"), stars = () => new Set((places?.stars || []).map(x => x.path)), nav = rail(dir, (paths, to, copy) => send(copy ? "copy" : "move", paths, to));

  // --- the top: where you are, or what you can do with what you selected ---
  const crumbs = el("span", { className: "crumbs" }); if (dir.includes("/")) { const b = el("a", { className: "ib upward", href: link(up(dir)), title: "Back", ariaLabel: "Back" }, icon("back")); crumbs.append(b); } dir.split("/").forEach((p, i, all) => { const path = all.slice(0, i + 1).join("/"), text = i ? p : SPACES[p], end = i === all.length - 1; if (i) crumbs.append(el("span", { className: "dim", textContent: "/" })); const c = end ? el("strong", { textContent: text }) : el("a", { href: link(path), textContent: text }); if (!end) target(c, path, (paths, to, copy) => send(copy ? "copy" : "move", paths, to)); crumbs.append(c); });
  const sorter = el("select", { ariaLabel: "Sort by", className: "sorter" }, ...["Name", "Newest", "Largest", "Kind"].map(t => el("option", { textContent: t }))), looks = el("button", { type: "button", className: "ib" });
  sorter.onchange = () => { [by, down] = [sorter.value, ""]; localStorage.order = by + ","; draw(); };
  looks.onclick = () => { localStorage.grid ? localStorage.removeItem("grid") : localStorage.grid = 1; draw(); };
  const infoButton = ibutton("info", "Details", () => { if (innerWidth < 1200) return details(picked.size === 1 ? [...picked][0] : dir); localStorage.about ? localStorage.removeItem("about") : localStorage.about = 1; about(); });
  const KIND = { pictures: ["Picture"], videos: ["Video"], music: ["Sound"], documents: ["PDF", "Document", "Table"] }, big = s => s[0].toUpperCase() + s.slice(1), choice = el("button", { type: "button", className: "ib", title: "Show only one kind", ariaLabel: "Show only one kind" }, icon("filter")); choice.setAttribute("aria-haspopup", "menu");
  const showOnly = k => { only = k; found = null; picked.clear(); search.oninput(); }; choice.onclick = () => menu(choice, [["", "Everything", "files"], ["pictures", "Pictures", "photo"], ["videos", "Videos", "video"], ["music", "Music", "music"], ["documents", "Documents", "doc"]].map(([k, text, i]) => ({ text, icon: k === only ? "tick" : i, run: () => showOnly(k) })), "Show");
  const ups = () => [{ text: "Upload files", icon: "up", run: () => files.click() }, { text: "Upload a folder", icon: "up", run: () => folder.click() }], phone = small();
  const newThings = () => [...(phone ? [...ups(), null] : []), { text: "New folder", icon: "newfolder", run: makeFolder }, { text: "New text file", icon: "doc", run: makeText }, ...(phone ? [] : [null, ...ups()]), clip && null, clip && { text: `Paste ${clip.paths.length === 1 ? last(clip.paths[0]) : clip.paths.length + " items"}`, icon: "copy", run: paste }];
  const make = el("button", { type: "button", textContent: phone ? "Add" : "New", className: phone ? "main" : "" }); make.setAttribute("aria-haspopup", "menu"); make.onclick = () => menu(make, newThings());
  // Searching: what is in this folder shows at once, the rest follows while you type.
  const hunt = Math.random().toString(36).slice(2, 10), find = el("form", { className: "finder", hidden: phone }, search), wide = () => virtual || (!narrow && words().length > 0);
  const deep = async () => { const mine = ++turn; try { const r = await api("GET", "/files/search" + q({ ...(wide() ? {} : { path: dir }), q: search.value.trim(), turn: `${hunt}.${mine}`, ...(only ? { kind: only } : {}) })); if (mine !== turn || !ctx.alive()) return; found = r.entries; whole = r.complete; } finally { if (mine === turn) { hunting = false; if (ctx.alive()) draw(); } } };
  search.oninput = () => { clearTimeout(timer); turn++; picked.clear(); hunting = words().join("").length > 1 || (!!only && !virtual); if (hunting) timer = setTimeout(act(null, deep), 280); else found = null; draw(); };
  search.onkeydown = e => { if (e.key === "Escape") { search.value = ""; search.oninput(); search.blur(); } }; find.onsubmit = e => { e.preventDefault(); if (small()) search.blur(); };
  const top = head("", ...(phone ? [ibutton("search", "Search files", () => { find.hidden = !find.hidden; if (find.hidden) { search.value = ""; search.oninput(); } else search.focus(); })] : []), find, ...(virtual ? [] : [make, ...(phone ? [] : [button("Upload", () => files.click(), "main")])]), files, folder); top.classList.add("filetop"); top.querySelector("h1").append(crumbs);
  view.append(top, el("div", { className: "filepage" }, nav, el("div", { className: "filemain" }, bar, copies, list), side)); ctx.on("leaving", () => spots.set(dir, { y: scrollY, shown }));  // to come back to the same place

  // --- the list ---
  const names = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }), first = (a, b) => b.folder - a.folder;
  const orders = { Name: (a, b) => first(a, b) || names(a, b), Newest: (a, b) => (b.seen || b.modified) - (a.seen || a.modified), Largest: (a, b) => a.folder - b.folder || b.size - a.size || names(a, b), Kind: (a, b) => first(a, b) || kind(a.name).word.localeCompare(kind(b.name).word) || names(a, b) };
  const words = () => search.value.toLowerCase().split(/\s+/).filter(Boolean), order = () => dir === "recent" ? "Newest" : orders[by] ? by : "Name";
  const sorted = () => { const w = words(), l = (found || entries).filter(f => w.every(x => f.name.toLowerCase().includes(x)) && (!only || (!f.folder && KIND[only].includes(kind(f.name).word)))).sort(orders[order()]); return down && dir !== "recent" ? l.reverse() : l; };
  async function load() { const r = await api("GET", dir === "recent" ? "/files/recent" : dir === "starred" ? "/files/places" : "/files" + q({ path: dir })); if (!ctx.alive()) return; if (dir === "starred") { places = r; r.entries = r.stars; } take(r); }
  function take(r) { const text = JSON.stringify(r.entries); before.set(dir, r); if (text === seen) return; seen = text; entries = r.entries; usb = !!r.usb && !Array.isArray(r.usb); const have = new Set(entries.map(pathOf)); if (!found) for (const p of [...picked]) if (!have.has(p)) picked.delete(p); draw(); }
  const thing = f => { const p = pathOf(f); return { path: p, name: f.name, folder: up(p).split("/").slice(1).join("/"), size: f.size, modified: f.modified, play: f.view }; };
  const face = (f, box) => { const k = !f.folder && kindOf(f.name); box.append(fileIcon(f.name, f.folder)); if (f.view && (k === "photos" || k === "video")) pics.add(box, thing(f)); return box; };
  function wire(node, f, path, tick) {
    rows.set(path, node); tick.onclick = e => { e.stopPropagation(); if (e.shiftKey) range(path); else flip(path); };
    node.onclick = e => { if (e.target.closest("input, .ib")) return; e.preventDefault(); if (e.shiftKey) range(path); else if (e.metaKey || e.ctrlKey || (picked.size && !soft)) flip(path); else act(null, () => open(f, path))(); };
    holding(node, () => flip(path)); node.oncontextmenu = e => { e.preventDefault(); if (e.pointerType === "touch") return; if (!picked.has(path)) { picked.clear(); picked.add(path); anchor = path; soft = true; mark(); } menu(e, actions()); };
    if (mouse) { node.draggable = true; node.ondragstart = e => { if (!picked.has(path)) { picked.clear(); picked.add(path); mark(); } e.dataTransfer.setData(DRAG, JSON.stringify([...picked])); e.dataTransfer.effectAllowed = "copyMove"; const n = picked.size; if (n > 1) { const g = el("div", { className: "ghost", textContent: n + " items" }); document.body.append(g); e.dataTransfer.setDragImage(g, -12, 10); setTimeout(() => g.remove()); } }; }
    if (f.folder) target(node, path, (paths, to, copy) => send(copy ? "copy" : "move", paths, to)); return node;
  }
  const flip = path => { if (soft && !picked.has(path)) picked.clear(); soft = false; picked.has(path) ? picked.delete(path) : picked.add(path); anchor = path; mark(); };
  const range = path => { soft = false; const all = [...rows.keys()], a = Math.max(0, all.indexOf(anchor)), b = all.indexOf(path); for (const p of all.slice(Math.min(a, b), Math.max(a, b) + 1)) picked.add(p); mark(); };
  const title = (f, path) => el(f.folder ? "a" : "button", { ...(f.folder ? { href: link(path) } : { type: "button" }), className: "fname", textContent: f.name, title: f.name });
  function draw() {
    const all = sorted(), star = stars(), grid = !!localStorage.grid, some = all.slice(0, shown), tick = f => el("input", { type: "checkbox", ariaLabel: "Select " + f.name }); rows.clear();
    looks.replaceChildren(icon(grid ? "rows" : "grid")); looks.title = looks.ariaLabel = grid ? "Show as list" : "Show as pictures"; sorter.value = order(); sorter.hidden = dir === "recent";
    const starred = path => star.has(path) && dir !== "starred" && el("span", { className: "starmark", title: "Starred" }, icon("star")), where = f => found || virtual ? el("small", { className: "dim", textContent: nice(up(pathOf(f))) }) : null, more = f => dots("Actions for " + f.name, () => { const p = pathOf(f); if (!picked.has(p)) { picked.clear(); picked.add(p); anchor = p; soft = true; mark(); } return actions(); });
    const col = (t, name, cls) => { const on = order() === t, b = el("button", { type: "button", className: "sortby " + cls, textContent: name + (on ? (down ? " ↑" : " ↓") : "") }); b.setAttribute("aria-pressed", on); b.onclick = () => { down = on && !down ? "1" : ""; by = t; localStorage.order = by + "," + down; draw(); }; return b; };
    const every = el("input", { type: "checkbox", ariaLabel: "Select all" }); every.onclick = () => { const on = picked.size < all.length; picked.clear(); if (on) all.forEach(f => picked.add(pathOf(f))); mark(); }; list.every = every; list.total = all.length;
    const heads = !!all.length && el("div", { className: "frow fhead" }, every, ...(grid || dir === "recent" ? [el("span", { className: "grow dim small", textContent: "Select all" })] : [el("span"), col("Name", "Name", "fmain"), col("Kind", "Kind", "fkind"), col("Largest", "Size", "fsize"), col("Newest", "Changed", "fdate"), el("span")]));
    const cells = l => l.map(f => { const p = pathOf(f), t = tick(f); return wire(el("div", { className: "cellbox" }, el("span", { className: "shot" }, face(f, el("span", { className: "face1" })), !f.folder && !kindOf(f.name) && el("b", { className: "ext", textContent: f.name.includes(".") ? f.name.split(".").pop().slice(0, 5) : "" })), el("span", { className: "cellname" }, title(f, p), starred(p)), t, more(f)), f, p, t); });
    const body = grid ? el("div", { className: "fgroups" }, ...[some.filter(f => f.folder), some.filter(f => !f.folder)].map((l, i) => l.length > 0 && el("div", { className: "gridview" + (i ? "" : " folders") }, ...cells(l))).filter(Boolean)) : el("div", {}, ...some.map(f => { const p = pathOf(f), t = tick(f); return wire(el("div", { className: "frow" }, t, face(f, el("span", { className: "mini" })), el("span", { className: "fmain" }, el("span", { className: "line1" }, title(f, p), starred(p)), where(f)), el("span", { className: "num fkind", textContent: kind(f.name, f.folder).word }), el("span", { className: "num fsize", textContent: f.folder ? "" : bytes(f.size) }), el("span", { className: "num fdate", textContent: f.seen ? ago(f.seen) : ago(f.modified), title: `${date(f.modified)} ${time(f.modified)}` }), more(f)), f, p, t); }));
    choice.classList.toggle("lit", !!only); const chip = (text, on, run) => { const b = el("button", { type: "button", className: "chip", textContent: text }); b.setAttribute("aria-pressed", on); b.onclick = run; return b; }, seek = words().length > 0, scope = n => () => { narrow = n; found = null; search.oninput(); };
    const filtered = (only || (seek && !virtual)) && el("div", { className: "chips narrower" }, ...(seek && !virtual ? [chip("Everywhere", !narrow, scope(false)), chip("In " + (SPACES[dir] || last(dir)), narrow, scope(true))] : []), only && chip(big(only) + "  ×", true, () => showOnly("")));
    list.replaceChildren(...[filtered, heads, body, all.length > shown && button(`Show more (${all.length - shown} left)`, () => { shown += grid ? 300 : 1000; draw(); }), !all.length && nothing(), found && !whole && all.length > 0 && el("p", { className: "dim small", textContent: "There is more. Type more of the name to find it." })].filter(Boolean));
    const n = all.filter(f => f.folder).length, size = all.reduce((s, f) => s + (f.folder ? 0 : f.size), 0); foot.textContent = small() && !hunting && !found ? all.length ? many(all.length, "item", "items") : "" : hunting ? "Searching" : found ? all.length ? many(all.length, "result", "results") : "" : all.length ? [n && many(n, "folder", "folders"), all.length > n && `${many(all.length - n, "file", "files")}, ${bytes(size)}`].filter(Boolean).join(", ") : ""; mark();
  }
  const nothing = () => {
    if (hunting) return el("p", { className: "empty", textContent: "Searching" }); if (words().length) return empty(`Nothing found for "${search.value.trim()}".`); if (only) return empty(`No ${only} here.`); if (dir === "recent") return empty("Files you open or add show up here."); if (dir === "starred") return empty("Star what you use most, in the menu with the three dots.");
    return el("div", { className: "nofiles" }, icon("up"), el("strong", { textContent: "This folder is empty" }), el("p", { className: "dim", textContent: mouse ? "Drop files or folders here, or choose them." : "Add photos, documents or anything else." }), el("div", { className: "row middle" }, button("Upload files", () => files.click(), "main"), button("New folder", makeFolder)));
  };
  // Shows what is selected, without drawing the list again.
  function mark() {
    for (const [p, r] of rows) { const on = picked.has(p); r.classList.toggle("chosen1", on); r.querySelector("input").checked = on; r.classList.toggle("cut", clip?.verb === "move" && clip.paths.includes(p)); }
    const n = picked.size; if (list.every) { list.every.checked = n > 0 && n === list.total; list.every.indeterminate = n > 0 && n < list.total; } list.classList.toggle("choosing", n > 0); list.classList.toggle("ticking", n > 0 && !soft);
    if (!n) bar.replaceChildren(foot, choice, sorter, looks, ...(small() ? [] : [infoButton]));
    else { const all = actions(), main = ["Download", "Share", "Move to", "Delete"].map(t => all.find(i => i && i.text === t)).filter(Boolean), more = el("button", { type: "button", textContent: "More" }); more.setAttribute("aria-haspopup", "menu"); more.onclick = () => menu(more, actions()); bar.replaceChildren(ibutton("close", "Select nothing", () => { picked.clear(); mark(); }), el("strong", { className: "grow", textContent: innerWidth <= 720 ? n : n === 1 ? last([...picked][0]) : n + " selected", ariaLabel: n + " selected" }), ...main.map(i => { const b = el("button", { type: "button", className: "act " + (i.danger ? "danger" : ""), title: i.text }, icon(i.icon), el("span", { textContent: i.text })); b.onclick = act(b, i.run); return b; }), more); }
    bar.classList.toggle("on", n > 0); about();
  }

  // --- what can be done ---
  function actions() {
    const paths = [...picked], n = paths.length, one = n === 1 && paths[0], f = one && (found || entries).find(x => pathOf(x) === one), on = paths.every(p => stars().has(p)), key = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl ";
    return [f && { text: "Open", icon: f.folder ? "files" : "go", run: () => open(f, one) }, !mouse && one && soft && { text: "Select", icon: "tick", run: () => { soft = false; mark(); } }, one && (virtual || found) && { text: "Show in its folder", icon: "files", run: () => { sessionStorage.pick = last(one); location.hash = link(up(one)); } }, { text: "Download", icon: "down", run: () => one ? save(one) : saveAll(paths) }, one && { text: "Share", icon: "link", run: () => share(one) }, { text: on ? "Remove star" : "Star", icon: "star", run: () => star(paths, !on) }, null,
      one && { text: "Rename", icon: "edit", hint: mouse && "F2", run: () => rename(one) }, n > 1 && !virtual && !found && { text: "Rename all", icon: "edit", run: () => renameMany(paths) }, { text: "Move to", icon: "move", run: () => choose("move", paths) }, { text: "Copy to", icon: "copy", run: () => choose("copy", paths) }, one && !virtual && !found && { text: "Duplicate", icon: "copy", run: () => send("copy", paths, up(one)) }, mouse && !virtual && { text: "Cut", icon: "move", hint: key + "X", run: () => hold("move", paths) }, mouse && { text: "Copy", icon: "copy", hint: key + "C", run: () => hold("copy", paths) }, null,
      one && ZIPS.test(one) && { text: "Unpack", icon: "zip", run: async () => { await api("POST", "/files/unpack" + q({ path: one })); await done(); await jobsNow(); } }, { text: "Make a zip", icon: "zip", run: async () => { await api("POST", "/files/pack", JSON.stringify({ paths, to: virtual ? up(paths[0]) : dir })); await done(); await jobsNow(); } }, one && { text: "Details", icon: "info", run: () => details(one) }, null, { text: "Delete", icon: "trash", danger: true, hint: mouse && "Del", run: () => remove(paths) }];
  }
  const done = async () => { picked.clear(); await load(); if (found) await deep(); mark(); };
  const star = async (paths, on) => { for (const path of paths) await api("POST", "/files/star" + q({ path, on: on ? 1 : 0 })); await nav.load(); seen = null; await done(); note(on ? "Starred. You find it under Starred" : "Star removed"); };
  const makeFolder = async () => { const n = await ask("Name for the new folder", "Create folder", ""); if (n) { await api("POST", "/files/folder" + q({ path: dir + "/" + n })); await load(); choosePath(dir + "/" + n); } };
  const makeText = async () => { let n = await ask("Name for the new text file", "Create", "Notes.txt"); if (!n) return; if (!n.includes(".")) n += ".txt"; await upload("/files" + q({ path: dir + "/" + n }), new Blob([])); await load(); const f = entries.find(e => e.name === n); if (f) await open(f, pathOf(f)); };
  const choosePath = p => { if (!rows.has(p)) return; picked.clear(); picked.add(p); anchor = p; mark(); rows.get(p).scrollIntoView({ block: "nearest" }); };
  const rename = async path => { const old = last(path), name = await ask(`New name for ${old}`, "Rename", old); if (name && name !== old) { await api("POST", "/files/rename" + q({ path, name })); await done(); choosePath(up(path) + "/" + name); nav.load().catch(() => {}); note(`Renamed to ${name}`, false, ["Undo", async () => { await api("POST", "/files/rename" + q({ path: up(path) + "/" + name, name: old })); await done(); }]); } };
  // Many at once: number them, replace a piece of the name, or add something to it. You see the result before anything happens.
  function renameMany(paths) {
    const set = new Set(paths), some = sorted().filter(f => set.has(pathOf(f))), how = el("select", { ariaLabel: "What to do" }, ...[["number", "Give them a name and a number"], ["replace", "Replace a piece of the name"], ["add", "Add something to the name"]].map(([value, textContent]) => el("option", { value, textContent }))), a = el("input", { maxLength: 120 }), b = el("input", { maxLength: 120 }), la = el("span"), lb = el("span"), sample = el("div", { className: "renames" }), wrong = el("p", { className: "bad small" }), ok = el("button", { className: "main", textContent: `Rename ${some.length}` });
    const parts = f => { const i = f.folder ? -1 : f.name.lastIndexOf("."); return i > 0 ? [f.name.slice(0, i), f.name.slice(i)] : [f.name, ""]; }, wide = String(some.length).length;
    const make = (f, i) => { const [stem, end] = parts(f), first = parseInt(b.value) || 0; return how.value === "number" ? `${a.value.trim()} ${String(first + i).padStart(Math.max(wide, String(first + some.length - 1).length), "0")}${end}`.trim() : how.value === "replace" ? (a.value ? stem.split(a.value).join(b.value) + end : f.name) : a.value + stem + b.value + end; };
    const names = () => Object.fromEntries(some.map((f, i) => [f.name, make(f, i)]));
    const draw1 = () => { const n = names(), l = Object.entries(n), will = Object.values(n), taken = new Set(entries.map(e => e.name).filter(x => !(x in n))), bad = how.value === "number" && !a.value.trim() ? "Type a name." : new Set(will).size < will.length ? "Two of them would get the same name." : will.some(x => !x.trim() || x.startsWith(".") || /[/\\]/.test(x)) ? "One of them would get a name that can't be used." : will.some(x => taken.has(x)) ? `There is already something named ${will.find(x => taken.has(x))}.` : ""; wrong.textContent = a.value || b.value ? bad : ""; ok.disabled = !!bad || l.every(([x, y]) => x === y); sample.replaceChildren(...l.slice(0, 5).map(([x, y]) => el("div", {}, el("span", { className: "dim", textContent: x }), icon("go"), el("span", { textContent: y }))), ...(l.length > 5 ? [el("p", { className: "dim small", textContent: `And ${l.length - 5} more.` })] : [])); };
    how.onchange = () => { const h = how.value; la.textContent = { number: "Name", replace: "Look for", add: "Before the name" }[h]; lb.textContent = { number: "Start counting at", replace: "Put this in its place", add: "After the name" }[h]; a.value = ""; b.value = h === "number" ? "1" : ""; draw1(); }; a.oninput = b.oninput = draw1; how.onchange();
    const form = el("form", { className: "gap" }, how, el("label", { className: "field" }, la, a), el("label", { className: "field" }, lb, b), sample, wrong, el("div", { className: "row end" }, ok)), close = popup(`Rename ${some.length} items`, form); close.box.classList.add("small-popup"); a.focus();
    form.onsubmit = act(ok, async () => { const n = names(), go = names => api("POST", "/files/rename-many", JSON.stringify({ folder: dir, names })); await go(n); close(); await done(); nav.load().catch(() => {}); note(`Renamed ${some.length} items`, false, ["Undo", async () => { await go(Object.fromEntries(Object.entries(n).map(([x, y]) => [y, x]))); await done(); }]); });
  }
  function hold(verb, paths) { clip = { verb, paths }; note(`${paths.length === 1 ? last(paths[0]) : paths.length + " items"} ready. Open a folder and choose Paste under New`, false, ["Forget it", () => { clip = null; mark(); }]); mark(); }
  const paste = async () => { if (!clip || virtual) return; const c = clip; if (c.verb === "move") clip = null; await send(c.verb, c.paths, dir); };
  // Move or copy into a folder. A move within one disk is instant and can be undone.
  async function send(verb, paths, to) {
    paths = paths.filter(p => p !== to && (verb === "copy" || up(p) !== to)); if (!paths.length) return; const moved = []; let jobs = 0;
    try { for (const path of paths) { const r = await api("POST", `/files/${verb}` + q({ path, to })); r.job ? jobs++ : moved.push([to + "/" + r.name, up(path), last(path)]); } }
    catch (e) { note(e.message, true); if (!moved.length && !jobs) return; } finally { await done(); nav.load().catch(() => {}); }
    if (moved.length) note(`Moved ${moved.length === 1 ? moved[0][2] : moved.length + " items"} to ${nice(to)}`, false, ["Undo", async () => { for (const [path, back] of moved) await api("POST", "/files/move" + q({ path, to: back })); await done(); note("Moved back"); }]);
    if (jobs) await jobsNow();
  }
  async function remove(paths) {
    const n = paths.length, what = n === 1 ? last(paths[0]) : n + " items"; const gone = []; let lost = 0; const drive = usb || paths.some(p => (places?.usb || []).some(u => p.startsWith(`shared/${u}/`)));
    if (drive && !await ask(`Delete ${what} from the USB drive? USB drives have no trash, so this can't be undone.`, "Delete")) return;
    try { await work(drive ? "Deleting" : "Moving to the trash", async step => { for (const path of paths) { step(n > 1 ? (gone.length + lost) / n : null, `${drive ? "Deleting" : "Moving to the trash:"} ${last(path)}`); const r = await api("DELETE", "/files" + q({ path })); picked.delete(path); r.id ? gone.push([r.id, path.split("/")[0]]) : lost++; } }); } finally { if (gone.length + lost) { await done(); nav.load().catch(() => {}); } }
    note(gone.length ? `Moved ${what} to the trash` : `Deleted ${what}`, false, gone.length && ["Undo", async () => { for (const [id, s] of gone) await api("POST", `/files/trash/${id}/restore` + q({ space: s })); await done(); note("Put back"); }]);
  }
  async function open(f, path) {
    if (f.folder) { location.hash = link(path); return; } const k = kindOf(f.name), x = thing(f), same = () => { const l = sorted().filter(y => !y.folder && y.view && kindOf(y.name) === k).map(thing); return [l, l.findIndex(y => y.path === path)]; };
    if (k === "photos" && f.view) { const [l, i] = same(); return look(l, l[i], () => load().catch(() => {})); }
    if (k === "video") return f.view ? watch(x) : void popup(f.name, cant(x));
    if (k === "music" && f.view) return play(...same());
    if (/\.pdf$/i.test(f.name) && mouse && !small()) { const { url } = await api("POST", "/files/link" + q({ path, view: 1 })), close = popup(f.name, el("iframe", { src: url, title: f.name }), [button("Download", () => save(path))]); close.box.classList.add("fread", "fpdf"); return; }
    if (/\.pdf$/i.test(f.name)) { const tab = window.open("", "_blank"); try { const { url } = await api("POST", "/files/link" + q({ path, view: 1 })); tab ? tab.location = url : location.href = url; } catch (e) { tab?.close(); throw e; } return; }
    if (PEEK.test(f.name)) return peek(f, path); return asText(f, path);
  }
  // Documents, tables and archives, read by the box itself.
  async function peek(f, path) {
    const zip = /\.zip$/i.test(f.name), csv = /\.[ct]sv$/i.test(f.name), body = el("div", {}, el("p", { className: "dim", textContent: "Opening" })), close = popup(f.name, body, [csv && button("Edit", () => { close(); return asText(f, path); }), zip && button("Unpack", async () => { close(); await api("POST", "/files/unpack" + q({ path })); await done(); await jobsNow(); }), button("Download", () => save(path))].filter(Boolean)); close.box.classList.add("fread");
    let r; try { r = await api("GET", "/files/peek" + q({ path })); } catch (e) { if (csv && e.code === 415) { close(); return asText(f, path); } return body.replaceChildren(cannot(f, path)); }
    const rest = !r.whole && el("p", { className: "dim small", textContent: "Only the first part is shown. Download it to see everything." });
    if (r.kind === "words") body.replaceChildren(el("div", { className: "ftext" }, ...(r.blocks.length ? r.blocks.map(([how, text]) => el({ h: "h3", p: "p", li: "li" }[how], { textContent: text })) : [empty("There is no text in it.")])), rest || "");
    else if (r.kind === "table") body.replaceChildren(r.rows.length ? el("div", { className: "fcells", tabIndex: 0 }, el("table", {}, el("tbody", {}, ...r.rows.map((row, i) => el("tr", {}, el("th", { textContent: i + 1 }), ...row.map(c => el("td", { textContent: c, className: /^-?[\d.,]+%?$/.test(c) ? "right" : "" }))))))) : empty("This table is empty."), r.sheets > 1 ? el("p", { className: "dim small", textContent: `The first of ${r.sheets} sheets.` }) : "", rest || "");
    else body.replaceChildren(el("p", { className: "dim small", textContent: `${many(r.count, "file", "files")}, ${bytes(r.size)} when unpacked` }), ...r.files.map(([name, size]) => item(el("span", { className: "zipped" }, fileIcon(name), el("span", { textContent: name })), num(bytes(size)))), rest || "");
  }
  const cannot = (f, path) => el("div", { className: "nofiles plainbox" }, fileIcon(f.name), el("strong", { textContent: f.name }), el("p", { className: "dim", textContent: `${kind(f.name).word}, ${bytes(f.size)}. Download it to open it on your device.` }), button("Download", () => save(path), "main"));
  async function asText(f, path) {
    const body = el("div"), close = popup(f.name, body, [button("Download", () => save(path))], () => body.replaceChildren()); close.box.classList.add("fread");
    try {
      const t = await api("GET", "/files/text" + q({ path })); if (!t.editable) return body.append(output(t.text), ...(t.whole ? [] : [empty("Only the beginning is shown.")]));
      const text = el("textarea", { value: t.text, className: "tall", ariaLabel: f.name, spellcheck: false }), windows = t.text.includes("\r\n"), put = async () => { await upload("/files" + q({ path, overwrite: 1 }), new Blob([windows ? text.value.replace(/\n/g, "\r\n") : text.value])); close(); note("Saved"); await load(); }, ok = button("Save", put, "main", "Saving " + f.name);
      text.onkeydown = e => { if (e.key === "s" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); ok.click(); } }; body.append(text, el("div", { className: "row end" }, ok)); text.focus(); text.setSelectionRange(0, 0);
    } catch (e) { body.replaceChildren(e.code === 415 ? cannot(f, path) : empty(`No preview: ${e.message}.`)); }
  }
  // Choose a folder to move or copy into.
  async function choose(verb, paths) {
    let at = virtual ? "mine" : dir; const Verb = verb === "move" ? "Move" : "Copy", what = paths.length === 1 ? last(paths[0]) : paths.length + " items", here = el("p", { className: "dim" }), kids = el("div", { className: "pick" }), body = el("div", {}, here, kids);
    const go = button(Verb + " here", async () => { close(); await send(verb, paths, at); }, "main"), fresh = button("New folder", async () => { const n = await ask("Name for the new folder", "Create folder", ""); if (n) { await api("POST", "/files/folder" + q({ path: at + "/" + n })); await into(at + "/" + n); } }), close = popup(`${Verb} ${what}`, body, [fresh, go]);
    const line = (text, pic, to) => { const b = el("button", { type: "button", className: "folderline" }, pic, el("span", { className: "grow", textContent: text })); b.onclick = act(b, () => into(to)); return b; };
    const into = async p => { const r = await api("GET", "/files" + q({ path: p })); at = p; here.textContent = nice(p); go.disabled = verb === "move" && paths.every(x => up(x) === p); const subs = r.entries.filter(f => f.folder && !paths.includes(p + "/" + f.name)).sort(orders.Name);
      kids.replaceChildren(...(p.includes("/") ? [line("Back to " + (up(p).includes("/") ? last(up(p)) : SPACES[up(p)]), icon("back"), up(p))] : [line(p === "mine" ? "Go to Shared" : "Go to My files", icon(p === "mine" ? "people" : "me"), p === "mine" ? "shared" : "mine")]), ...subs.map(f => line(f.name, fileIcon("", true), p + "/" + f.name)), ...(subs.length ? [] : [empty("No folders in here.")])); };
    await into(at);
  }

  // --- details: beside the list on a big screen, or as a window ---
  async function facts(path) {
    const i = await api("GET", "/files/info" + q({ path })), k = kind(i.name, i.folder), f = { name: i.name, folder: i.folder, size: i.size, modified: i.modified, view: !i.folder && /photo|video/.test(k.icon), path }, root = !path.includes("/"), row = (a, b) => el("div", { className: "fact" }, el("span", { className: "dim", textContent: a }), el("span", { textContent: b }));
    return el("div", { className: "gap" }, el("span", { className: "shot bigface" }, face(f, el("span", { className: "face1" }))), el("strong", { textContent: root ? SPACES[path] : i.name }), el("div", {}, row("Kind", k.word), row("Size", (i.whole ? "" : "more than ") + bytes(i.size)), i.folder && row("Inside", `${many(i.files, "file", "files")}, ${many(i.folders, "folder", "folders")}`), row("Changed", `${date(i.modified)} ${time(i.modified)}`), !root && row("Where", nice(up(path))), i.links > 0 && row("Shared", many(i.links, "link", "links"))), !root && el("div", { className: "row" }, button("Download", () => save(path)), button("Share", () => share(path))));
  }
  let told = "", late;
  function about() {
    const on = !!localStorage.about && innerWidth >= 1200; infoButton.setAttribute("aria-pressed", on); side.hidden = !on; if (!on) { told = ""; return; } const path = picked.size === 1 ? [...picked][0] : picked.size ? "" : virtual ? "" : dir; if (path === told && side.children.length) return; told = path; clearTimeout(late);
    if (!path) return side.replaceChildren(empty(picked.size ? picked.size + " selected" : "Select something to see its details.")); late = setTimeout(async () => { try { const n = await facts(path); if (told === path && ctx.alive()) side.replaceChildren(n); } catch (e) { if (told === path) side.replaceChildren(empty(e.message)); } }, 150);
  }
  async function details(path) { if (virtual && !path.includes("/")) return note("Select a file first"); popup("Details", await facts(path)).box.classList.add("small-popup"); }

  // --- keys ---
  const keys = e => {
    if (!ctx.alive()) return removeEventListener("keydown", keys); if (document.querySelector("dialog[open], .menushade") || e.target.closest?.("input:not([type=checkbox]), textarea, select")) return; const cmd = e.metaKey || e.ctrlKey, k = e.key.toLowerCase(), all = [...rows.keys()], one = picked.size === 1 && [...picked][0], run = fn => { e.preventDefault(); act(null, fn)(); };
    if (cmd && k === "a") run(() => { sorted().forEach(f => picked.add(pathOf(f))); mark(); }); else if (cmd && picked.size && !getSelection().toString() && (k === "c" || k === "x")) run(() => hold(k === "c" || virtual ? "copy" : "move", [...picked])); else if (cmd && k === "v" && clip) run(paste);
    else if (cmd || e.altKey) return; else if (e.key === "Escape" && picked.size) run(() => { picked.clear(); mark(); }); else if (e.key === "F2" && one) run(() => rename(one)); else if ((e.key === "Delete" || e.key === "Backspace") && picked.size) run(() => remove([...picked])); else if (e.key === "Backspace" && dir.includes("/")) run(() => { location.hash = link(up(dir)); }); else if (e.key === "/") run(() => search.focus());
    else if (e.key === "Enter" && one && !e.target.closest("button, a")) run(() => open((found || entries).find(f => pathOf(f) === one), one));
    else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && all.length && !e.target.closest(".places")) { e.preventDefault(); const i = all.indexOf(anchor), n = Math.max(0, Math.min(all.length - 1, i < 0 ? 0 : i + (e.key === "ArrowDown" ? 1 : -1))); if (!e.shiftKey) picked.clear(); soft = !e.shiftKey; picked.add(all[n]); anchor = all[n]; mark(); rows.get(anchor).scrollIntoView({ block: "nearest" }); }
  }; addEventListener("keydown", keys);
  list.oncontextmenu = e => { if (virtual || e.target.closest(".frow, .cellbox, button")) return; e.preventDefault(); menu(e, newThings()); };

  // --- progress of copies ---
  let jobs = [], ran = false, known = new Set(); const busy = j => j.state === "running" || j.state === "waiting";
  async function jobsNow() {
    const was = new Set(jobs.filter(busy).map(j => j.id)), fresh = !ran; ran = true; jobs = (await api("GET", "/files/jobs")).jobs; if (!ctx.alive()) return;
    copies.replaceChildren(...jobs.filter(busy).map(j => { const m = meter(j.done / (j.size || 1), j.what); m.classList.add("grow"); return item(`${j.what} ${j.name}`, m, num(j.state === "waiting" ? "waiting" : `${bytes(j.done)} of ${bytes(j.size)}`), button("Stop", async () => { await api("DELETE", "/files/jobs/" + j.id); await jobsNow(); })); }));
    const ended = jobs.filter(j => (was.has(j.id) || (!fresh && !known.has(j.id))) && !busy(j)); known = new Set(jobs.map(j => j.id));
    for (const j of ended) j.state === "failed" ? note(`${j.what} ${j.name} failed: ${j.error}`, true) : note(j.note || `${j.what} ${j.name} ${j.state === "done" ? "finished" : "stopped"}`); if (ended.length) await load();
  }
  ctx.on("uploaded", () => load().catch(() => {})); ctx.every(1500, async () => { if (jobs.some(busy)) await jobsNow(); }); ctx.every(15000, async () => { if (!picked.size && !found) await load(); });

  // --- uploads ---
  async function begin(l) {
    if (!l.length) return; if (virtual) throw Error("Open a folder first, then add files to it"); await load(); const have = new Set(entries.map(f => f.name)), clash = [...new Set(l.map(x => x.path.split("/")[0]))].filter(n => have.has(n)); let replace = false;
    if (clash.length) { const old = usb ? "The old versions are lost, because USB drives have no trash." : "The old versions go to the trash."; replace = await ask(`${clash.length === 1 ? clash[0] + " is" : clash.length + " of these are"} already here. Files with the same name will be replaced. ${old}`, "Upload and replace"); if (!replace) return; }
    sendAll(l.map(x => ({ file: x.file, path: dir + "/" + x.path, replace })));
  }
  files.onchange = act(null, async () => { const l = [...files.files].map(file => ({ file, path: file.name })); files.value = ""; await begin(l); });
  folder.onchange = act(null, async () => { const l = [...folder.files].map(file => ({ file, path: file.webkitRelativePath })); folder.value = ""; await begin(l); });
  const outside = e => e.dataTransfer.types.includes("Files"); view.ondragover = e => { e.preventDefault(); if (outside(e)) list.classList.add("drop"); }; view.ondragleave = e => { if (!view.contains(e.relatedTarget)) list.classList.remove("drop"); };
  view.ondrop = e => { e.preventDefault(); list.classList.remove("drop"); if (!outside(e)) return; const all = dropped(e.dataTransfer.items); act(null, async () => begin(await all))(); };
  if (before.has(dir)) take(before.get(dir)); if (spot) scrollTo(0, spot.y); await Promise.all([load(), nav.load().catch(() => {})]); if (places?.stars.length) draw(); if (spot) scrollTo(0, spot.y);
  const once = k => { const v = sessionStorage[k]; sessionStorage.removeItem(k); return v; }, wanted = once("open"), pick = once("pick"), looked = once("find");
  if (wanted) { const f = entries.find(e => e.name === wanted && !e.folder); if (f) act(null, () => open(f, pathOf(f)))(); } if (pick) choosePath(dir + "/" + pick); if (looked) { find.hidden = false; search.value = looked; search.oninput(); } await jobsNow();
}

const plain = (view, at, title, info, ...actions) => { const list = el("div"), nav = rail(at); const top = head(title, ...actions); top.classList.add("filetop"); left = at; view.append(top, el("div", { className: "filepage" }, nav, el("div", { className: "filemain" }, info, list))); nav.load().catch(() => {}); return list; };
const line = (f, under, ...kids) => el("div", { className: "frow still" }, el("span", { className: "mini" }, fileIcon(f.name, f.folder)), el("span", { className: "fmain" }, el("span", { className: "fname", textContent: f.name }), el("small", { className: "dim", textContent: under })), ...kids);
async function trash(view) {
  const info = el("p", { className: "dim small" }), wipe = el("button", { type: "button", className: "danger", textContent: "Empty the trash" }), list = plain(view, "trash", "Trash", info, wipe); wipe.hidden = true;
  async function load() {
    const r = await api("GET", "/files/trash"), left = e => Math.max(1, Math.ceil(r.days - (Date.now() / 1000 - e.deleted) / 86400)), some = ["mine", "shared"].filter(s => r.entries.some(e => e.space === s)); info.textContent = `Things here are erased after ${r.days} days.`; wipe.hidden = !some.length;
    wipe.onclick = () => menu(wipe, some.map(s => ({ text: `Erase everything from ${SPACES[s]}`, icon: "trash", danger: true, run: async () => { if (await ask(`Erase everything in the trash of ${SPACES[s]}? This can't be undone.`, "Erase")) { await work("Emptying the trash", () => api("DELETE", "/files/trash" + q({ space: s }))); await load(); } } })));
    list.replaceChildren(...(r.entries.length ? r.entries.map(e => line(e, `From ${nice(e.from)}. Deleted ${ago(e.deleted)}, erased in ${many(left(e), "day", "days")}`, button("Put back", async () => { const x = await api("POST", `/files/trash/${e.id}/restore` + q({ space: e.space })); await load(); note(`Put back ${x.restored}`); }), dots("Actions for " + e.name, () => [{ text: "Erase now", icon: "trash", danger: true, run: async () => { if (await ask(`Erase ${e.name}? This can't be undone.`, "Erase")) { await api("DELETE", `/files/trash/${e.id}` + q({ space: e.space })); await load(); } } }]))) : [empty("The trash is empty.")]));
  }
  await load();
}
const showLink = url => { const full = location.origin + url, i = el("input", { value: full, readOnly: true, className: "grow", ariaLabel: "Link" }); i.onfocus = () => i.select(); return el("div", { className: "row" }, i, button("Copy", () => copyText(full), "main")); };
function share(path) {
  const days = el("select", { ariaLabel: "How long it works" }, ...[[1, "1 day"], [7, "7 days"], [30, "30 days"]].map(([value, textContent]) => el("option", { value, textContent }))); days.value = 7;
  const body = el("div", {}, el("p", { className: "dim", textContent: "Anyone at home with the link can download this. End it any time under Links." }), el("div", { className: "row end" }, days, button("Create link", async () => { const { url } = await api("POST", "/files/share" + q({ path, days: days.value })); body.replaceChildren(showLink(url)); }, "main")));
  body.className = "gap"; popup("Share " + last(path), body);
}
async function links(view) {
  const list = plain(view, "links", "Links", el("p", { className: "dim small", textContent: "Anyone on your network can use these without logging in." }));
  async function load() { const { shares } = await api("GET", "/files/shares"); list.replaceChildren(...(shares.length ? shares.map(s => line({ name: s.name, folder: !/\.[^.]+$/.test(s.name) }, `${nice(s.path)}. Works until ${date(s.ends)}`, button("Copy link", () => copyText(location.origin + s.url)), button("End", async () => { await api("DELETE", "/files/shares/" + s.id); await load(); note("That link no longer works"); }))) : [empty("No links yet. Choose Share in the menu of a file to make one.")])); }
  await load();
}
