import { api, q, el, head, section, button, act, ask, empty, note, popup, session, hold, toggle } from "/ui.js";
import { music, play, start, queue, press, cover, coverBox, songName, songBy, favourite, remove, save, clock } from "/player.js";
import { icon } from "/icons.js"; import { menu, dots } from "/menu.js"; import { addMedia, dropped } from "/uploads.js";
const TABS = { "": "Home", songs: "Songs", albums: "Albums", artists: "Artists", lists: "Playlists", favourites: "Favourites" }, INSIDE = { album: "albums", artist: "artists", list: "lists" };
const to = (tab, name) => "#/audio/" + tab + (name ? "/" + encodeURIComponent(name) : ""), many = (n, word = "song") => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const albumOf = x => x.path.split("/")[0] + "/" + x.folder + "|" + (x.album || "");  // the same name the box gives it
const playtime = s => { const m = Math.round(s / 60); return !s ? "" : m < 1 ? "under a minute" : m < 60 ? m + " min" : `${Math.floor(m / 60)} h ${m % 60} min`; }, all = list => list.reduce((n, x) => n + (x.length || 0), 0);
const facts = (...l) => el("p", { className: "dim", textContent: l.filter(Boolean).join(" · ") });

export default async function (view, ctx) {
  const at = ctx.path.indexOf("/"), tab = at < 0 ? ctx.path : ctx.path.slice(0, at), name = at < 0 ? "" : ctx.path.slice(at + 1), own = session.user && !session.key;
  const body = el("div", { className: "musicbody" }), find = el("input", { type: "search", placeholder: "Search music", ariaLabel: "Search music", value: tab === "find" ? name : "" });
  const tabs = el("nav", { className: "tabs", ariaLabel: "Music" }, ...Object.entries(TABS).map(([k, t]) => { const a = el("a", { href: "#/audio" + (k && "/" + k), textContent: t }); if (k === (INSIDE[tab] || tab)) a.setAttribute("aria-current", "page"); return a; }));
  const pictures = async () => {
    const c = await api("GET", "/media/covers"), about = c => c.looking ? "Looking for covers now. They show up by themselves" : c.found ? `${many(c.found, "cover")} found so far` : "Nothing had to be found yet", state = el("p", { className: "dim small", textContent: about(c) });
    popup("Covers", el("div", { className: "gap" }, toggle("Find missing covers", c.on, async on => { state.textContent = about(await api("PUT", "/media/covers", JSON.stringify({ on }))); }, "Asks MusicBrainz, a free music database. It gets the names of artists, albums and songs, nothing else"), state, el("p", { className: "dim small", textContent: "Your own picture always wins: put it next to the songs as cover.jpg." }))).box.classList.add("small-popup");
  };
  view.append(head("Music", find, session.admin && dots("More for music", () => [{ text: "Covers", icon: "photos", run: pictures }]), button("Add music", () => addMedia("music"), "main")), section("", tabs, body));

  // --- pieces ---
  const near = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { near.unobserve(e.target); cover(e.target, e.target.song); } }, { rootMargin: "300px" }), art = (x, kind) => { const b = coverBox(x, kind); near.observe(b); return b; };
  let seen = "", showing = [], turn = 0;
  // Draws only what is new, so nothing jumps while the page looks again by itself.
  const show = (data, make) => { const text = JSON.stringify(data); if (text === seen) return; seen = text; showing = []; body.replaceChildren(...make().filter(Boolean)); paint(); };
  const paint = () => { const now = music.list[music.at]?.path; for (const [x, row] of showing) row.classList.toggle("on", x.path === now); };
  const again = () => { seen = ""; return open(); };
  // A picture with a name below it, and a round button that plays it right away.
  const card = (picture, title, about, href, songs, round) => {
    const go = press("play", `Play ${title}`, async () => { const l = await songs(); if (!l.length) throw Error("There are no songs in it yet"); await start(l, false); }, "big playdot");
    return el("div", { className: "record" + (round ? " round" : "") }, el("a", { href }, picture, el("strong", { textContent: title }), el("span", { className: "dim small", textContent: about })), go);
  };
  const inAlbum = async id => (await api("GET", "/media" + q({ kind: "music", album: id, most: 2000 }))).items, byArtist = async n => (await api("GET", "/audio/artist" + q({ name: n }))).items;
  const albumCard = (a, plain) => card(art(a, "shot"), a.name, plain ? [a.year, many(a.songs)].filter(Boolean).join(" · ") : a.artist || many(a.songs), to("album", a.id), () => inAlbum(a.id));
  const artistCard = a => card(art(a, "shot"), a.name, many(a.songs), to("artist", a.name), () => byArtist(a.name), true);
  const collage = l => { const c = l.covers || []; return c.length > 1 ? el("span", { className: "shot collage" }, ...[0, 1, 2, 3].map(i => art(c[i % c.length], "mini"))) : c.length ? art(c[0], "shot") : el("span", { className: "shot" }, icon("queue")); };
  const grid = cards => el("div", { className: "records" }, ...cards), shelf = (title, cards, more) => cards.length > 0 && el("section", {}, el("div", { className: "head" }, el("h2", { textContent: title }), more && el("a", { href: more, textContent: "See all" })), el("div", { className: "shelf" }, ...cards));
  const playShuffle = list => [button("Play", () => start(list, false), "main withicon"), button("Shuffle", () => start(list, true), "withicon")].map((b, i) => { b.prepend(icon(i ? "shuffle" : "play")); return b; });
  // The top of an album, an artist or a playlist.
  const cap = (picture, title, about, list, more) => el("div", { className: "recordhead" }, picture, el("div", { className: "gap" }, el("h2", { textContent: title }), ...about, el("div", { className: "row" }, ...(list.length ? playShuffle(list) : []), more)));

  async function addTo(songs) {
    const { playlists } = await api("GET", "/media/playlists"), paths = songs.map(x => x.path), done = n => { close(); note(`Added to ${n}`); };
    const fresh = async () => { const n = await ask("Name of the playlist", "Create", ""); if (n) { await api("POST", "/media/playlists", JSON.stringify({ name: n, paths })); done(n); } }; let close = () => {}; if (!playlists.length) return fresh();
    close = popup("Add to a playlist", el("div", { className: "gap" }, ...playlists.map(l => button(l.name, async () => { await api("PUT", "/media/playlists/" + l.id, JSON.stringify({ add: paths })); done(l.name); }, "choice")), button("New playlist", fresh, "main"))); close.box.classList.add("small-popup");
  }
  const star = async (list, on) => { await favourite(list, on); if (tab === "favourites") await again(); };
  // The lines of songs. o: numbers instead of pictures, hide "album" or "artist", list: the playlist it is
  function tunes(list, o = {}) {
    const line = (x, i) => {
      const on = () => music.list[music.at]?.path === x.path, go = act(null, () => on() ? music.audio.paused ? music.audio.play() : music.audio.pause() : play(list, i));
      const actions = () => [{ text: "Play next", icon: "queue", run: () => queue([x]) }, { text: "Play last", icon: "down", run: () => queue([x], true) }, null,
        own && { text: x.fav ? "Take off my favourites" : "Add to my favourites", icon: "star", run: async () => { await star([x], !x.fav); mark(); } }, own && { text: "Add to a playlist", icon: "plus", run: () => addTo([x]) },
        !o.numbers && { text: "Go to the album", icon: "circle", href: to("album", albumOf(x)) }, x.artist && tab !== "artist" && { text: "Go to the artist", icon: "me", href: to("artist", x.artist) },
        ...(o.list ? [null, i > 0 && { text: "Move up", icon: "up", run: () => move(i, i - 1) }, i < list.length - 1 && { text: "Move down", icon: "down", run: () => move(i, i + 1) }, { text: "Take off this playlist", icon: "close", run: () => move(i, -1) }] : []),
        null, { text: "Download", icon: "down", run: () => save(x) }, own && { text: "Move to the trash", icon: "trash", danger: true, run: async () => { if ((await remove([x])).length) await again(); } }];
      const move = async (from, where) => { const l = list.map(y => y.path), [p] = l.splice(from, 1); if (where >= 0) l.splice(where, 0, p); await api("PUT", "/media/playlists/" + o.list.id, JSON.stringify({ paths: l })); await again(); };
      const heart = own && press("star", "", async () => { await star([x], !x.fav); mark(); }, "heart"), mark = () => { if (heart) { heart.classList.toggle("lit", !!x.fav); heart.title = heart.ariaLabel = x.fav ? "Take off my favourites" : "Add to my favourites"; } }; mark();
      const lead = el("span", { className: "lead" }, o.numbers ? el("span", { className: "dim", textContent: x.track || i + 1 }) : art(x), el("span", { className: "leadplay" }, icon("play")), el("span", { className: "waves", ariaHidden: "true" }, el("i"), el("i"), el("i")));
      const by = o.hide !== "artist" ? songBy(x) : "", row = el("div", { className: "tune" }, lead, el("span", { className: "tuneword" }, el("button", { type: "button", className: "link", textContent: songName(x), onclick: go }), by && el("span", { className: "dim small", textContent: by })),
        !o.numbers && !o.short && (x.album ? el("a", { className: "tunealbum dim", href: to("album", albumOf(x)), textContent: x.album }) : el("span", { className: "tunealbum" })), el("span", { className: "tunetime dim", textContent: x.times ? x.times + " times" : x.length ? clock(x.length) : "" }), heart || el("span"), dots(`Actions for ${songName(x)}`, actions));
      row.onclick = e => { if (!e.target.closest("a, button")) go(e); }; row.oncontextmenu = e => { if (matchMedia("(hover: hover)").matches) { e.preventDefault(); menu(e, actions()); } }; hold(row, () => menu(row, actions(), songName(x))); showing.push([x, row]); return row;
    };
    return el("div", { className: "tunes" + (o.numbers ? " numbered" : "") + (o.short ? " compact" : "") }, ...list.map(line));
  }

  // --- pages ---
  const nothing = () => el("div", { className: "panel welcome" }, el("span", { className: "appicon" }, icon("music")), el("strong", { textContent: "No music yet" }), el("p", { className: "dim", textContent: "Add songs or whole album folders, or drop them here." }), button("Add music", () => addMedia("music"), "main"));
  async function home() {
    const r = await api("GET", "/audio"), mix = async kind => { const { items } = await api("GET", "/audio/mix" + q({ kind })); if (!items.length) throw Error({ favourites: "Press the star next to songs you like first", most: "Listen a while first. What you play twice or more ends up here" }[kind] || "There are no songs for this yet"); await play(items, 0); };
    const MIXES = [["all", "Surprise me", "shuffle", `From all ${many(r.count)}`], ["favourites", "My favourites", "star", r.favourites ? many(r.favourites) : "Star songs you like"], ["most", "Played a lot", "repeat", r.most.length ? "What you keep coming back to" : "Fills up as you listen"], ["forgotten", "Not heard lately", "clock", "Songs you may have forgotten"]];
    show(r, () => !r.count ? [nothing()] : [el("section", {}, el("div", { className: "mixes" }, ...MIXES.map(([k, t, i, about]) => { const b = el("button", { type: "button", className: "mix mix-" + k }, icon(i), el("span", {}, el("strong", { textContent: t }), el("span", { className: "small", textContent: about }))); b.onclick = act(b, () => mix(k)); return b; }))),
      r.last.length > 0 && section("Played last", tunes(r.last.slice(0, 6), { short: true })), shelf("New albums", r.albums.map(a => albumCard(a)), to("albums")), r.most.length > 0 && section("You play these most", tunes(r.most, { short: true }))]);
  }
  const SORT = { title: "By title", name: "By folder", new: "Newest first" }, chooser = (key, names, first) => { const s = el("select", { ariaLabel: "Sort by" }, ...Object.entries(names).map(([value, textContent]) => el("option", { value, textContent }))); s.value = localStorage[key] in names ? localStorage[key] : first; s.onchange = act(null, () => { localStorage[key] = s.value; return again(); }); return s; };
  const bar = (words, ...kids) => el("div", { className: "musicbar" }, el("span", { className: "dim grow", textContent: words }), ...kids);
  let shown = 200;
  async function songs() {
    const sort = localStorage["sort-music"] in SORT ? localStorage["sort-music"] : "title", ask1 = most => api("GET", "/media" + q({ kind: "music", sort, most })), r = await ask1(shown), more = el("div");
    const every = async mixed => start(r.total > r.items.length ? (await ask1(5000)).items : r.items, mixed);
    show([sort, r.items, r.total], () => !r.total ? [nothing()] : [bar(many(r.total), chooser("sort-music", SORT, "title"), ...playShuffle([]).map((b, i) => { b.onclick = act(b, () => every(!!i)); return b; })), tunes(r.items), more]);
    if (more.isConnected && r.items.length < r.total) { const end = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { end.disconnect(); shown = Math.min(5000, shown + 300); if (ctx.alive()) songs().catch(() => {}); } }, { rootMargin: "1200px" }); end.observe(more); }
  }
  async function albums() {
    const ORDER = { name: ["By name", a => a.name.toLowerCase()], artist: ["By artist", a => (a.artist + "|" + a.name).toLowerCase()], new: ["Newest first", a => -a.modified], year: ["By year", a => -a.year] }, names = Object.fromEntries(Object.entries(ORDER).map(([k, v]) => [k, v[0]])), r = await api("GET", "/media/albums"), key = ORDER[localStorage["sort-albums"]] || ORDER.name;
    r.albums.sort((a, b) => { const x = key[1](a), y = key[1](b); return x < y ? -1 : x > y ? 1 : 0; }); show(r, () => r.albums.length ? [bar(many(r.albums.length, "album"), chooser("sort-albums", names, "name")), grid(r.albums.map(a => albumCard(a)))] : [nothing()]);
  }
  async function artists() { const r = await api("GET", "/audio/artists"); show(r, () => r.artists.length ? [bar(many(r.artists.length, "artist")), grid(r.artists.map(artistCard))] : [nothing()]); }
  async function album() {
    const list = await inAlbum(name), x = list[0]; if (!x) return show(0, () => [empty("This album is no longer on the box.")]);
    const who = [...new Set(list.map(y => y.artist || ""))], one = who.length === 1 ? who[0] : "", by = one ? el("a", { href: to("artist", one), textContent: one }) : el("span", { textContent: who.length > 1 ? "Various artists" : "Unknown artist" }), title = x.album || x.folder.split("/").at(-1) || "Other songs", pic = list.find(y => y.art) || list.find(y => y.pic) || x;
    show(list, () => [cap(art(pic, "shot"), title, [el("p", {}, by), facts(Math.max(...list.map(y => y.year || 0)) || "", many(list.length), playtime(all(list)))], list, dots(`Actions for ${title}`, () => [{ text: "Play next", icon: "queue", run: () => queue(list) }, own && { text: "Add to a playlist", icon: "plus", run: () => addTo(list) }, own && { text: "Add all to my favourites", icon: "star", run: async () => { await favourite(list, true); await again(); } }, !!pic.pic && pic.pic !== "1" && { text: "Wrong cover, take it off", icon: "close", run: async () => { await api("DELETE", "/media/cover" + q({ path: pic.path })); await again(); } }, { text: "Show in Files", icon: "files", href: "#/files/" + (x.path.split("/")[0] + "/" + x.folder).split("/").map(encodeURIComponent).join("/") }])), tunes(list, { numbers: true, hide: one ? "artist" : "" })]);
  }
  async function artist() {
    const list = await byArtist(name), { albums } = await api("GET", "/media/albums"), theirs = new Set(list.map(albumOf)), mine = albums.filter(a => theirs.has(a.id)).sort((a, b) => b.year - a.year); if (!list.length) return show(0, () => [empty("Nothing by this artist any more.")]);
    show([list, mine], () => [cap(art(list.find(y => y.art) || list.find(y => y.pic) || list[0], "shot round"), list[0].artist || name, [facts(many(mine.length, "album"), many(list.length), playtime(all(list)))], list), shelf("Albums", mine.map(a => albumCard(a, true))), section("Songs", tunes(list, { hide: "artist" }))]);
  }
  const create = async () => { const n = await ask("Name of the playlist", "Create", ""); if (n) { const { id } = await api("POST", "/media/playlists", JSON.stringify({ name: n })); location.hash = to("list", id); } };
  async function lists() {
    if (!own) return show(0, () => [empty("Create an account first to make playlists.")]); const { playlists } = await api("GET", "/media/playlists");
    show(playlists, () => [bar(many(playlists.length, "playlist"), button("New playlist", create)), playlists.length ? grid(playlists.map(l => card(collage(l), l.name, many(l.songs), to("list", l.id), async () => (await api("GET", "/media/playlists/" + l.id)).items))) : empty("No playlists yet. Make one, or press the three dots next to a song.")]);
  }
  async function list() {
    const r = await api("GET", "/media/playlists/" + name), mine = { id: name, name: r.name }, covers = [...new Map(r.items.map(x => [albumOf(x), x])).values()].slice(0, 4);
    show(r, () => [cap(collage({ covers }), r.name, [facts(many(r.items.length), playtime(all(r.items)), r.missing && `${r.missing} no longer on the box`)], r.items, dots(`Actions for ${r.name}`, () => [{ text: "Rename", icon: "edit", run: async () => { const n = await ask("New name", "Rename", r.name); if (n) { await api("PUT", "/media/playlists/" + name, JSON.stringify({ name: n })); await again(); } } }, { text: "Delete", icon: "trash", danger: true, run: async () => { if (await ask(`Delete the playlist ${r.name}? The songs stay on the box.`, "Delete")) { await api("DELETE", "/media/playlists/" + name); location.hash = to("lists"); } } }])), r.items.length ? tunes(r.items, { list: mine }) : empty("Nothing on it yet. Press the three dots next to a song and choose Add to a playlist.")]);
  }
  async function favourites() { const { items } = await api("GET", "/media" + q({ kind: "music", fav: 1, sort: "title", most: 5000 })); show(items, () => items.length ? [bar([many(items.length), playtime(all(items))].filter(Boolean).join(" · "), ...playShuffle(items)), tunes(items)] : [empty("No favourites yet. Press the star next to a song.")]); }
  async function found() {
    const words = find.value.trim().toLowerCase().split(/\s+/).filter(Boolean), mine = ++turn, fits = t => words.every(w => t.toLowerCase().includes(w)); if (!words.length) return;
    const [r, a, b] = await Promise.all([api("GET", "/media" + q({ kind: "music", q: words.join(" "), sort: "title", most: 100 })), api("GET", "/media/albums"), api("GET", "/audio/artists")]); if (mine !== turn || !ctx.alive()) return;
    const as = a.albums.filter(x => fits(x.name + " " + x.artist)).slice(0, 20), who = b.artists.filter(x => fits(x.name)).slice(0, 20); show([words, r.items, as, who], () => r.items.length + as.length + who.length ? [shelf("Artists", who.map(artistCard)), shelf("Albums", as.map(x => albumCard(x))), r.items.length > 0 && section("Songs", tunes(r.items))] : [empty("Nothing found.")]);
  }

  const open = { songs, albums, artists, lists, favourites, album, artist, list, find: found }[tab] || home;
  // What you search for stays in the address, so Back returns to it.
  let typing; find.oninput = () => { clearTimeout(typing); typing = setTimeout(act(null, async () => { const w = find.value.trim(); if (w) { history.replaceState(null, "", to("find", w)); for (const a of tabs.children) a.removeAttribute("aria-current"); await found(); } else location.hash = "#/audio"; }), 220); };
  view.ondragover = e => { e.preventDefault(); view.classList.add("drop"); }; view.ondragleave = e => { if (!view.contains(e.relatedTarget)) view.classList.remove("drop"); };
  view.ondrop = e => { e.preventDefault(); view.classList.remove("drop"); const files = dropped(e.dataTransfer.items); act(null, async () => { const f = await files; if (f.length) addMedia("music", f); })(); };
  await open(); if (tab === "find") find.focus({ preventScroll: true });
  music.changed = () => { if (ctx.alive()) paint(); }; const look = () => { if (!document.querySelector("dialog[open], .menushade") && !(tab !== "find" && find.value)) return open(); };
  ctx.on("uploaded", () => setTimeout(() => look()?.catch(() => {}), 1500)); ctx.every(20000, look);
}
