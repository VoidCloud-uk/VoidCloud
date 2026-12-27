import { api, q, el, head, section, item, num, button, act, ask, popup, empty, note, session, hold } from "/ui.js";
import { music, play, queue, press, cover, coverBox, songName, songBy, pictures, shot, save, saveAll, favourite, remove } from "/player.js";
import { icon } from "/icons.js";
import { dots } from "/menu.js";
import { addMedia, dropped } from "/uploads.js";
const KINDS = { photos: "Photos", video: "Videos", music: "Music" };
const monthName = m => { const [y, n] = m.split("-"); return new Date(+y, n - 1, 15).toLocaleDateString([], { month: "long", year: "numeric" }); };
let last = "photos";
const MUSIC = { songs: "Songs", albums: "Albums", lists: "Playlists" };

// Puts songs on a playlist, or on a new one.
async function addTo(songs) {
  const { playlists } = await api("GET", "/media/playlists"), paths = songs.map(x => x.path), done = name => { close(); note(`Added to ${name}`); };
  const close = popup("Add to a playlist", el("div", { className: "gap" }, ...playlists.map(l => button(l.name, async () => { await api("PUT", "/media/playlists/" + l.id, JSON.stringify({ add: paths })); done(l.name); }, "choice")), button("New playlist", async () => { const name = await ask("Name of the playlist", "Create", ""); if (name) { await api("POST", "/media/playlists", JSON.stringify({ name, paths })); done(name); } }, "main"))); close.box.classList.add("small-popup");
}
export default async function (view, ctx) {
  if (!ctx.inside && (ctx.path === "video" || ctx.path === "music")) { location.replace(ctx.path === "video" ? "#/video" : "#/audio"); return; }
  if (!ctx.inside) ctx = { ...ctx, path: "photos" };
  const kind = last = KINDS[ctx.path] ? ctx.path : last, tabs = el("nav", { className: "tabs", ariaLabel: "Kinds" }), list = el("div"), going = el("div", { className: "gap" }), more = el("div", { className: "row" }), info = el("p", { className: "dim small", role: "status" });
  const search = el("input", { type: "search", placeholder: "Search " + KINDS[kind].toLowerCase(), ariaLabel: "Search" }), sort = el("select", { ariaLabel: "Sort by" }, el("option", { value: "new", textContent: "Newest" }), el("option", { value: "name", textContent: "By folder" })), months = el("select", { ariaLabel: "Month" }), key = "sort-" + kind;
  sort.value = localStorage[key] || (kind === "photos" ? "new" : "name"); months.hidden = true; if (kind === "music") { sort.replaceChildren(el("option", { value: "title", textContent: "By title" }), el("option", { value: "name", textContent: "By folder" }), el("option", { value: "new", textContent: "Newest" })); sort.value = localStorage[key] || "title"; }
  let mode = kind === "music" ? localStorage.music || "songs" : "", album = null, playlist = null; if (mode && !MUSIC[mode]) mode = "songs"; const modes = el("div", { className: "row", hidden: true });
  const bar = el("div", { className: "row bar", hidden: true }), chosen = new Map(), own = session.user && !session.key; let choosing = false, starred = false;
  const pick = x => { chosen.has(x.path) ? chosen.delete(x.path) : chosen.set(x.path, x); tools(); return chosen.has(x.path); }; pick.has = x => chosen.has(x.path);
  const choose = button("Select", () => { choosing = !choosing; chosen.clear(); draw(); }), stars = button("Favourites", async () => { starred = !starred; stars.ariaPressed = String(starred); await load(); tools(); }); stars.replaceChildren(icon("star"), el("span", { textContent: "Favourites" })); stars.classList.add("starry"); stars.ariaLabel = "Favourites"; stars.ariaPressed = "false"; stars.hidden = choose.hidden = true; const rest = kind === "music" ? null : dots("More for these", () => [{ text: "Select", icon: "check", run: () => choose.click() }, own && !starred && { text: "Only favourites", icon: "star", run: () => stars.click() }, null, ...[...sort.options].map(o => ({ text: o.textContent + (o.value === sort.value ? ", as now" : " first".repeat(o.value === "new")), icon: o.value === "new" ? "clock" : "files", run: () => { sort.value = o.value; return sort.onchange(); } }))]);
  let items = [], total = 0, turn = 0, seen = "", busy = false; const pics = pictures(ctx);
  function tools() {
    const some = [...chosen.values()], n = some.length, all = !!n && some.every(x => x.fav); choose.textContent = choosing ? "Done" : "Select"; choose.hidden = !choosing; stars.hidden = !starred; bar.hidden = !choosing; if (!choosing) return;
    bar.replaceChildren(el("strong", { className: "grow", textContent: n ? `${n} selected` : "Tap the ones you want" }), ...(n ? [button("Download", () => n === 1 ? save(some[0]) : saveAll([...chosen.keys()]), "main"), own && button(all ? "Remove from favourites" : "Add to favourites", async () => { await favourite(some, !all); note(all ? "Removed from favourites" : "Added to favourites"); await load(0, false, items.length); draw(); }),
      button("Delete", async () => { for (const x of await remove(some)) chosen.delete(x.path); await load(0, true, items.length); draw(); }, "danger"), button("Clear", () => { chosen.clear(); draw(); })] : [button("Select all shown", () => { for (const x of items) chosen.set(x.path, x); draw(); })]).filter(Boolean));
  }
  function draw() {
    tools();
    const now = music.list[music.at], redo = () => { if (ctx.alive()) load(0, false, items.length).catch(() => {}); };
    if (kind === "music") {
      const top = album || playlist, own1 = own, row = (x, i) => {
        const n = item(button(songName(x), () => play(items, i), "link"), x.album && num(""), press("queue", "Play next", () => queue([x])), own1 && press("plus", "Add to a playlist", () => addTo([x])), playlist && press("close", "Take off this playlist", async () => { await api("PUT", "/media/playlists/" + playlist.id, JSON.stringify({ paths: items.filter((_, k) => k !== i).map(y => y.path) })); await load(); })); const art = coverBox(x); n.prepend(art); if (x.art) art.wanted = x;
        n.querySelector(".num")?.remove(); if (now && now.path === x.path) n.classList.add("playingnow"); n.querySelector(".name").append(el("div", { className: "dim small", textContent: [songBy(x), x.artist && x.album].filter(Boolean).join(", ") })); return n;
      };
      const big = album && coverBox({ path: album.path, modified: album.modified }, "shot"); if (big) cover(big, big.song);
      list.replaceChildren(...(top ? [el("div", { className: "albumhead" }, ...[big, el("div", { className: "gap" }, el("h2", { textContent: top.name }), el("p", { className: "dim", textContent: `${album ? album.artist + ", " : ""}${items.length === 1 ? "1 song" : items.length + " songs"}${playlist?.missing ? `, ${playlist.missing} no longer on the box` : ""}` }), el("div", { className: "row" }, ...[items.length && button("Play", () => play(items, 0), "main"), items.length && album && own && button("Add to a playlist", () => addTo(items)), playlist && button("Rename", async () => { const name = await ask("New name", "Rename", playlist.name); if (name) { await api("PUT", "/media/playlists/" + playlist.id, JSON.stringify({ name })); await load(); } }), playlist && button("Delete", async () => { if (await ask(`Delete the playlist ${playlist.name}? The songs stay on the box.`, "Delete")) { await api("DELETE", "/media/playlists/" + playlist.id); playlist = null; await load(); } }, "danger"), button("Back", () => { album = playlist = null; return load(); })].filter(Boolean)))].filter(Boolean))] : []), el("div", {}, ...items.map(row)));
      list.querySelectorAll(".item > .mini").forEach(m => { if (m.wanted) art.observe(m); });
    }
    else {  // newest first gets a heading for every month
      const groups = []; for (const x of items) { const g = sort.value === "new" ? x.month : ""; if (!groups.length || groups.at(-1)[0] !== g) groups.push([g, []]); groups.at(-1)[1].push(x); }
      list.replaceChildren(...groups.flatMap(([g, some]) => [g && el("h2", { className: "month", textContent: monthName(g) }), el("div", { className: kind === "photos" ? "photos" : "films" }, ...some.map(x => { const s = shot(pics, x, items, redo, choosing && pick); return choosing || !own ? s : hold(s, () => { choosing = true; chosen.set(x.path, x); draw(); }); }))].filter(Boolean)));
    }
    if (!items.length) list.replaceChildren(starred ? empty("No favourites yet. Open a photo and press Add to favourites.") : search.value || months.value ? empty("Nothing found.") : el("div", { className: "panel gap" }, el("strong", { textContent: `No ${KINDS[kind].toLowerCase()} yet` }), el("p", { className: "dim", textContent: "Drop some here. Photos in My files or Shared show up too." }), el("div", { className: "row" }, button("Add " + KINDS[kind].toLowerCase(), () => addMedia(kind), "main"))));
    more.replaceChildren(...(items.length < total ? [button(`Show more (${total - items.length} left)`, () => load(items.length))] : []));
  }
  // Covers are fetched when they come on screen.
  const art = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { art.unobserve(e.target); if (e.target.song) cover(e.target, e.target.song); } }, { rootMargin: "200px" });
  async function shelves() {
    const mine = ++turn, words = search.value.trim().toLowerCase(), fits = t => t.toLowerCase().includes(words), counts = (await api("GET", "/media" + q({ kind, most: 1 }))).counts; let cards;
    if (mode === "albums") { const { albums } = await api("GET", "/media/albums"); cards = albums.filter(a => fits(a.name + " " + a.artist)).map(a => { const b = coverBox({ path: a.path, modified: a.modified }, "shot"); art.observe(b); return el("button", { type: "button", className: "album", onclick: act(null, () => { album = a; return load(); }) }, b, el("strong", { textContent: a.name }), el("span", { className: "dim small", textContent: `${a.artist ? a.artist + ", " : ""}${a.songs === 1 ? "1 song" : a.songs + " songs"}` })); }); }
    else { const { playlists } = await api("GET", "/media/playlists"); cards = playlists.filter(l => fits(l.name)).map(l => el("button", { type: "button", className: "album", onclick: act(null, () => { playlist = l; return load(); }) }, el("span", { className: "shot" }, icon("queue")), el("strong", { textContent: l.name }), el("span", { className: "dim small", textContent: l.songs === 1 ? "1 song" : l.songs + " songs" }))); }
    if (!ctx.alive() || mine !== turn) return; seen = ""; items = []; total = 0; more.replaceChildren(); info.hidden = true; heads(counts);
    list.replaceChildren(...[mode === "lists" && own && el("div", { className: "row" }, button("New playlist", async () => { const name = await ask("Name of the playlist", "Create", ""); if (name) { await api("POST", "/media/playlists", JSON.stringify({ name })); await load(); } }, "main")), cards.length ? el("div", { className: "albums" }, ...cards) : empty(words ? "Nothing found." : mode === "albums" ? "No albums yet. Add some music and it is sorted into albums by itself." : own ? "No playlists yet. Make one, then press the plus next to a song." : "Create an account first to make playlists.")].filter(Boolean));
  }
  const heads = counts => {
    tabs.replaceChildren(...Object.entries(KINDS).map(([k, t]) => { const a = el("a", { href: "#/media/" + k, textContent: `${t} (${counts[k].toLocaleString()})` }); if (k === kind) a.setAttribute("aria-current", "page"); return a; }));
    if (mode) { modes.replaceChildren(...Object.entries(MUSIC).map(([k, t]) => { const b = button(t, () => { mode = localStorage.music = k; album = playlist = null; return load(); }); b.ariaPressed = String(k === mode); return b; })); sort.hidden = mode !== "songs"; }
  };
  async function load(skip = 0, fresh = false, most = 200) {
    if (mode && mode !== "songs" && !album && !playlist) return shelves();
    if (playlist) { const mine = ++turn, r = await api("GET", "/media/playlists/" + playlist.id); if (!ctx.alive() || mine !== turn) return; playlist = { ...playlist, name: r.name, missing: r.missing }; const text = JSON.stringify(r); if (text === seen) return; seen = text; items = r.items; total = items.length; draw(); return; }
    const mine = ++turn, r = await api("GET", "/media" + q({ kind, q: search.value.trim(), album: album?.id || "", sort: sort.value, month: months.value, fav: starred ? 1 : 0, skip, most: Math.max(200, most), fresh: fresh ? 1 : 0 })); if (!ctx.alive() || mine !== turn) return;
    info.textContent = r.dating ? `Finding out when your photos and videos were taken, ${r.dating.toLocaleString()} left.` : r.whole ? "" : "There is a lot here, so only a part is shown."; info.hidden = !info.textContent;
    const text = JSON.stringify([skip, album?.id, r]); if (text === seen) return; seen = text; items = skip ? [...items, ...r.items] : r.items; total = r.total;
    heads(r.counts);
    if (document.activeElement !== months) { const was = months.value; months.replaceChildren(el("option", { value: "", textContent: "All dates" }), ...r.months.map(([m, n]) => el("option", { value: m, textContent: `${monthName(m)} (${n})` }))); months.value = was; months.hidden = r.months.length < 2 && !was; }
    if (!skip) going.replaceChildren(...(r.going.length ? [el("h2", { textContent: "Carry on watching" }), el("div", { className: "films" }, ...r.going.map(x => shot(pics, x, [x], () => load(0, false, items.length).catch(() => {}))))] : [])); draw(); return r;
  }
  let typing; search.oninput = () => { clearTimeout(typing); typing = setTimeout(act(null, () => load()), 250); }; sort.onchange = act(null, async () => { localStorage[key] = sort.value; await load(); }); months.onchange = act(null, () => load());
  // More appears by itself when you reach the end.
  const end = new IntersectionObserver(async es => { if (!ctx.alive()) return end.disconnect(); if (busy || !items.length || items.length >= total || !es.some(e => e.isIntersecting)) return; busy = true; try { await load(items.length); } catch {} finally { busy = false; end.unobserve(more); end.observe(more); } }, { rootMargin: "900px" });
  music.changed = () => { if (ctx.alive() && kind === "music" && items.length) draw(); };
  view.ondragover = e => { e.preventDefault(); view.classList.add("drop"); }; view.ondragleave = e => { if (!view.contains(e.relatedTarget)) view.classList.remove("drop"); };
  view.ondrop = e => { e.preventDefault(); view.classList.remove("drop"); const all = dropped(e.dataTransfer.items); act(null, async () => { const files = await all; if (files.length) addMedia(kind, files); })(); };
  view.append((ctx.inside ? el("div", { className: "row" }, search, months, kind === "music" && sort, stars, choose, rest) : head("Photos", search, months, stars, choose, rest, button("Add " + KINDS[kind].toLowerCase(), () => addMedia(kind), "main"))), section("", modes, info, bar, going, list, more)); await load(); end.observe(more);
  const again = () => { if (!busy && !document.querySelector("dialog[open]")) return load(0, false, items.length); };  // new files appear by themselves
  ctx.on("uploaded", () => load(0, true, items.length).catch(() => {})); ctx.every(4000, async () => { if (!info.hidden) await again(); }); ctx.every(20000, again);
}
