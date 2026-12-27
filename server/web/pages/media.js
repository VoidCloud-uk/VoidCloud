import { api, q, el, head, section, button, act, empty, note, session, hold } from "/ui.js";
import { pictures, shot, save, saveAll, favourite, remove } from "/player.js";
import { icon } from "/icons.js";
import { dots } from "/menu.js";
import { addMedia, dropped } from "/uploads.js";
const KINDS = { photos: "Photos", video: "Videos" };
const monthName = m => { const [y, n] = m.split("-"); return new Date(+y, n - 1, 15).toLocaleDateString([], { month: "long", year: "numeric" }); };
export default async function (view, ctx) {
  if (!ctx.inside && (ctx.path === "video" || ctx.path === "music")) { location.replace(ctx.path === "video" ? "#/video" : "#/audio"); return; }
  const kind = ctx.inside && KINDS[ctx.path] ? ctx.path : "photos", list = el("div"), going = el("div", { className: "gap" }), more = el("div", { className: "row" }), info = el("p", { className: "dim small", role: "status" });
  const search = el("input", { type: "search", placeholder: "Search " + KINDS[kind].toLowerCase(), ariaLabel: "Search" }), sort = el("select", { ariaLabel: "Sort by" }, el("option", { value: "new", textContent: "Newest" }), el("option", { value: "name", textContent: "By folder" })), months = el("select", { ariaLabel: "Month" }), key = "sort-" + kind;
  sort.value = localStorage[key] || (kind === "photos" ? "new" : "name"); months.hidden = true;
  const bar = el("div", { className: "row bar", hidden: true }), chosen = new Map(), own = session.user && !session.key; let choosing = false, starred = false;
  const pick = x => { chosen.has(x.path) ? chosen.delete(x.path) : chosen.set(x.path, x); tools(); return chosen.has(x.path); }; pick.has = x => chosen.has(x.path);
  const choose = button("Select", () => { choosing = !choosing; chosen.clear(); draw(); }), stars = button("Favourites", async () => { starred = !starred; stars.ariaPressed = String(starred); await load(); tools(); }); stars.replaceChildren(icon("star"), el("span", { textContent: "Favourites" })); stars.classList.add("starry"); stars.ariaLabel = "Favourites"; stars.ariaPressed = "false"; stars.hidden = choose.hidden = true; const rest = dots("More for these", () => [{ text: "Select", icon: "check", run: () => choose.click() }, own && !starred && { text: "Only favourites", icon: "star", run: () => stars.click() }, null, ...[...sort.options].map(o => ({ text: o.textContent + (o.value === sort.value ? ", as now" : " first".repeat(o.value === "new")), icon: o.value === "new" ? "clock" : "files", run: () => { sort.value = o.value; return sort.onchange(); } }))]);
  let items = [], total = 0, turn = 0, seen = "", busy = false; const pics = pictures(ctx);
  function tools() {
    const some = [...chosen.values()], n = some.length, all = !!n && some.every(x => x.fav); choose.textContent = choosing ? "Done" : "Select"; choose.hidden = !choosing; stars.hidden = !starred; bar.hidden = !choosing; if (!choosing) return;
    bar.replaceChildren(el("strong", { className: "grow", textContent: n ? `${n} selected` : "Tap the ones you want" }), ...(n ? [button("Download", () => n === 1 ? save(some[0]) : saveAll([...chosen.keys()]), "main"), own && button(all ? "Remove from favourites" : "Add to favourites", async () => { await favourite(some, !all); note(all ? "Removed from favourites" : "Added to favourites"); await load(0, false, items.length); draw(); }),
      button("Delete", async () => { for (const x of await remove(some)) chosen.delete(x.path); await load(0, true, items.length); draw(); }, "danger"), button("Clear", () => { chosen.clear(); draw(); })] : [button("Select all shown", () => { for (const x of items) chosen.set(x.path, x); draw(); })]).filter(Boolean));
  }
  function draw() {
    tools();
    const redo = () => { if (ctx.alive()) load(0, false, items.length).catch(() => {}); };
    // Newest first gets a heading for every month.
    const groups = []; for (const x of items) { const g = sort.value === "new" ? x.month : ""; if (!groups.length || groups.at(-1)[0] !== g) groups.push([g, []]); groups.at(-1)[1].push(x); }
    list.replaceChildren(...groups.flatMap(([g, some]) => [g && el("h2", { className: "month", textContent: monthName(g) }), el("div", { className: kind === "photos" ? "photos" : "films" }, ...some.map(x => { const s = shot(pics, x, items, redo, choosing && pick); return choosing || !own ? s : hold(s, () => { choosing = true; chosen.set(x.path, x); draw(); }); }))].filter(Boolean)));
    if (!items.length) list.replaceChildren(starred ? empty("No favourites yet. Open a photo and press Add to favourites.") : search.value || months.value ? empty("Nothing found.") : el("div", { className: "panel gap" }, el("strong", { textContent: `No ${KINDS[kind].toLowerCase()} yet` }), el("p", { className: "dim", textContent: "Drop some here. Photos in My files or Shared show up too." }), el("div", { className: "row" }, button("Add " + KINDS[kind].toLowerCase(), () => addMedia(kind), "main"))));
    more.replaceChildren(...(items.length < total ? [button(`Show more (${total - items.length} left)`, () => load(items.length))] : []));
  }
  async function load(skip = 0, fresh = false, most = 200) {
    const mine = ++turn, r = await api("GET", "/media" + q({ kind, q: search.value.trim(), sort: sort.value, month: months.value, fav: starred ? 1 : 0, skip, most: Math.max(200, most), fresh: fresh ? 1 : 0 })); if (!ctx.alive() || mine !== turn) return;
    info.textContent = r.dating ? `Finding out when your photos and videos were taken, ${r.dating.toLocaleString()} left.` : r.whole ? "" : "There is a lot here, so only a part is shown."; info.hidden = !info.textContent;
    const text = JSON.stringify([skip, r]); if (text === seen) return; seen = text; items = skip ? [...items, ...r.items] : r.items; total = r.total;
    if (document.activeElement !== months) { const was = months.value; months.replaceChildren(el("option", { value: "", textContent: "All dates" }), ...r.months.map(([m, n]) => el("option", { value: m, textContent: `${monthName(m)} (${n})` }))); months.value = was; months.hidden = r.months.length < 2 && !was; }
    if (!skip) going.replaceChildren(...(r.going.length ? [el("h2", { textContent: "Carry on watching" }), el("div", { className: "films" }, ...r.going.map(x => shot(pics, x, [x], () => load(0, false, items.length).catch(() => {}))))] : [])); draw(); return r;
  }
  let typing; search.oninput = () => { clearTimeout(typing); typing = setTimeout(act(null, () => load()), 250); }; sort.onchange = act(null, async () => { localStorage[key] = sort.value; await load(); }); months.onchange = act(null, () => load());
  // More appears by itself when you reach the end.
  const end = new IntersectionObserver(async es => { if (!ctx.alive()) return end.disconnect(); if (busy || !items.length || items.length >= total || !es.some(e => e.isIntersecting)) return; busy = true; try { await load(items.length); } catch {} finally { busy = false; end.unobserve(more); end.observe(more); } }, { rootMargin: "900px" });
  view.ondragover = e => { e.preventDefault(); view.classList.add("drop"); }; view.ondragleave = e => { if (!view.contains(e.relatedTarget)) view.classList.remove("drop"); };
  view.ondrop = e => { e.preventDefault(); view.classList.remove("drop"); const all = dropped(e.dataTransfer.items); act(null, async () => { const files = await all; if (files.length) addMedia(kind, files); })(); };
  view.append((ctx.inside ? el("div", { className: "row" }, search, months, stars, choose, rest) : head("Photos", search, months, stars, choose, rest, button("Add " + KINDS[kind].toLowerCase(), () => addMedia(kind), "main"))), section("", info, bar, going, list, more)); await load(); end.observe(more);
  const again = () => { if (!busy && !document.querySelector("dialog[open]")) return load(0, false, items.length); };  // new files appear by themselves
  ctx.on("uploaded", () => load(0, true, items.length).catch(() => {})); ctx.every(4000, async () => { if (!info.hidden) await again(); }); ctx.every(20000, again);
}
