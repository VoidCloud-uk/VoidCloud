// Photos, videos and music, for every page. An item is { path, name, folder, size, modified, play } as /media gives it.
import { api, q, el, button, act, ask, note, popup, work, bytes, date, session } from "/ui.js";
import { icon } from "/icons.js"; import { menu, dots } from "/menu.js";
const TYPES = { photos: /\.(jpe?g|png|gif|webp|hei[cf]|avif)$/i, video: /\.(mp4|m4v|webm|mkv|mov|avi|wmv|ts|m2ts|mpe?g|flv)$/i, music: /\.(mp3|m4a|ogg|opus|flac|wav|aac|wma)$/i };
export const kindOf = name => Object.keys(TYPES).find(k => TYPES[k].test(name));
export const clock = s => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); };
export const where = x => (x.path.startsWith("shared/") ? "Shared" : "My files") + (x.folder ? " / " + x.folder.split("/").join(" / ") : "");
// An address the browser can open. Used again for a while, so nothing is asked twice.
const links = new Map(); addEventListener("loggedout", () => links.clear());
export async function url(path) { const old = links.get(path); if (old && Date.now() - old[1] < 6 * 3600e3) return old[0]; const u = (await api("POST", "/files/link" + q({ path, view: 1, quiet: 1 }))).url; links.set(path, [u, Date.now()]); return u; }
const seen = path => api("POST", "/files/seen" + q({ path })).catch(() => {});  // for the Recent list
export const save = async x => { el("a", { href: (await api("POST", "/files/link" + q({ path: x.path }))).url, download: "" }).click(); };
// Several files or folders arrive as one .zip.
export const saveAll = async paths => { el("a", { href: (await api("POST", "/files/zip", JSON.stringify({ paths }))).url, download: "" }).click(); };
export const favourite = (list, on) => api("POST", "/media/favourites", JSON.stringify({ paths: list.map(x => x.path), on })).then(() => { for (const x of list) x.fav = on; const now = music.list[music.at]; if (now && list.some(x => x.path === now.path)) { now.fav = on; starred(now); } });
// Asks first. Gives the items that are gone.
export async function remove(list) {
  const usb = list.some(x => x.path.startsWith("shared/USB-")), what = list.length === 1 ? list[0].name : list.length + " items", gone = [];
  if (!await ask(usb ? `Delete ${what}? USB drives have no trash, so this can't be undone.` : `Move ${what} to the trash? You can put ${list.length === 1 ? "it" : "them"} back for 30 days.`, usb ? "Delete" : "Move to trash")) return gone;
  try { await work(usb ? "Deleting" : "Moving to the trash", async step => { for (const x of list) { step(list.length > 1 ? gone.length / list.length : null); await api("DELETE", "/files" + q({ path: x.path })); gone.push(x); } }); }
  catch (e) { note(`${gone.length} of ${list.length} are gone. ${e.message}`, true); return gone; }
  note(usb ? `Deleted ${what}` : `Moved ${what} to the trash`); return gone;
}
async function raw(path) { const r = await fetch(path, { headers: { Authorization: "Bearer " + session.token } }); const b = r.ok && await r.blob(); if (!b || !b.size) throw Error("not there"); return b; }

// --- small pictures -----------------------------------------------------
// Most photos have one inside. For the rest, and for videos, this browser makes one and gives it to the box, so it
// has to be made only once. The box itself is too slow for that.
const small = new Map(), failed = new Set(), id = x => x.path + "|" + x.modified; addEventListener("loggedout", () => { small.forEach(u => URL.revokeObjectURL(u)); small.clear(); failed.clear(); });
const keepSmall = (x, blob) => { const u = URL.createObjectURL(blob); small.set(id(x), u); if (small.size > 4000) { const [k, old] = small.entries().next().value; small.delete(k); URL.revokeObjectURL(old); } return u; };
const until = (e, name, ms = 15000) => new Promise((ok, fail) => { const t = setTimeout(() => fail(Error("too slow")), ms); e.addEventListener(name, () => { clearTimeout(t); ok(); }, { once: true }); e.addEventListener("error", () => { clearTimeout(t); fail(Error("can't be shown")); }, { once: true }); });
async function make(x) {
  let e, w, h;
  if (kindOf(x.path) === "video") {
    e = el("video", { muted: true, playsInline: true, preload: "auto" }); e.src = await url(x.path);
    try { await until(e, "loadeddata"); const seen = until(e, "seeked"); e.currentTime = Math.min(2, e.duration / 4 || 0); await seen; } catch (err) { e.removeAttribute("src"); e.load(); throw err; } w = e.videoWidth; h = e.videoHeight;
  } else { e = new Image(); e.src = await url(x.path); await until(e, "load", 30000); w = e.naturalWidth; h = e.naturalHeight; }
  const part = Math.min(1, 400 / Math.max(w, h)), c = el("canvas", { width: Math.max(1, Math.round(w * part)), height: Math.max(1, Math.round(h * part)) }), g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.drawImage(e, 0, 0, c.width, c.height);
  if (e.tagName === "VIDEO") { e.removeAttribute("src"); e.load(); }
  const blob = await new Promise((ok, no) => c.toBlob(b => b ? ok(b) : no(Error("no picture")), "image/jpeg", .75));
  api("PUT", "/media/thumb" + q({ path: x.path }), blob).catch(() => {}); return blob;
}
// const pics = pictures(ctx); pics.add(element, item) puts the small picture into the element once it is on screen.
export function pictures(ctx) {
  let busy = 0, making = 0; const wanted = [], todo = [], items = new WeakMap();
  const put = (box, u) => { const i = el("img", { src: u, alt: "", decoding: "async" }); box.classList.add("pictured"); box.prepend(i); };
  async function pump() {
    if (!ctx.alive()) return seen.disconnect();
    if (busy < 5 && wanted.length) { busy++; const box = wanted.pop(), x = items.get(box); try { put(box, keepSmall(x, await raw("/media/thumb" + q({ path: x.path, v: x.modified })))); } catch { if (x.play && x.size < (kindOf(x.path) === "video" ? 1e10 : 3e7) && !failed.has(id(x))) todo.push(box); } busy--; pump(); }
    if (!making && todo.length && !wanted.length) { making = 1; const box = todo.shift(), x = items.get(box); if (box.isConnected) try { put(box, keepSmall(x, await make(x))); } catch { failed.add(id(x)); } making = 0; pump(); }
  }
  const seen = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { seen.unobserve(e.target); wanted.push(e.target); pump(); } }, { rootMargin: "400px" });
  return { add(box, x) { const have = small.get(id(x)); if (have) return put(box, have); items.set(box, x); seen.observe(box); } };
}
// A tile with a picture and a name for a photo or video. list: what Next goes through. pick(x): choose it instead of opening it.
export function shot(pics, x, list, done, pick) {
  const film = kindOf(x.path) === "video", b = el("button", { type: "button", className: film ? "film" : "photo", title: x.name, ariaLabel: x.name }), box = el("span", { className: "shot" }, icon(film ? "video" : "photo"));
  if (film) { b.append(box, el("strong", { textContent: x.name }), el("span", { className: "dim small", textContent: x.at ? `${clock(x.at)} of ${clock(x.length)}` : [x.when && (x.guess ? "around " : "") + date(x.when), bytes(x.size), !x.play && "plays in VLC"].filter(Boolean).join(", ") })); box.append(el("i", { className: "playmark" })); if (x.at) { const m = el("span", { className: "meter" }, el("i")); m.firstChild.style.width = 100 * x.at / x.length + "%"; box.append(m); } } else b.append(box);
  if (x.fav) box.append(el("i", { className: "favmark" }, icon("star"))); if (x.play) pics.add(box, x);
  if (pick) { box.append(el("i", { className: "pickmark" }, icon("tick"))); const mark = on => { b.classList.toggle("chosen", on); b.ariaPressed = String(on); }; mark(pick.has(x)); b.onclick = () => mark(pick(x)); return b; }
  b.onclick = act(b, async () => film ? x.play ? watch(x, done) : void popup(x.name, cant(x)) : look(list.filter(y => kindOf(y.path) === "photos"), x, done)); return b;
}

// --- controls shared by the music bar and the video player ---
// A button with only an icon. Its name shows when you point at it.
export const press = (name, label, fn, kind = "") => { const b = el("button", { type: "button", className: "ib " + kind, title: label, ariaLabel: label }, icon(name)); b.onclick = async () => { try { await fn(); } catch (e) { note(e.message, true); } }; b.show = (n, l) => { b.replaceChildren(icon(n)); b.title = b.ariaLabel = l; }; return b; };
const LINE = v => { v.style.setProperty("--at", 100 * (v.value - v.min) / ((v.max - v.min) || 1) + "%"); };  // how far a slider is filled
const slide = (label, max, step) => el("input", { type: "range", className: "slide", min: 0, max, step, value: 0, ariaLabel: label });
// Joins play, position and sound of an <audio> or <video> to its controls.
function controls(m, until) {
  const on = (name, fn) => m.addEventListener(name, fn, { signal: until });
  const go = press("play", "Play", () => m.paused ? m.play() : m.pause(), "big"), at = slide("Position", 1, .1), now = el("span", { className: "num", textContent: "0:00" }), all = el("span", { className: "num", textContent: "0:00" }), sound = slide("Volume", 1, .05), quiet = press("volume", "Mute", () => { m.muted = !m.muted; }); let held = false; sound.classList.add("sound");
  if (!until) m.volume = +(localStorage.volume ?? 1); const long = () => m.duration > 0 && isFinite(m.duration) ? m.duration : 0;
  const draw = () => { now.textContent = clock(held ? +at.value : m.currentTime); at.setAttribute("aria-valuetext", now.textContent); if (!held) at.value = m.currentTime; LINE(at); };
  const size = () => { at.max = long() || 1; all.textContent = clock(long()); draw(); }, state = () => m.paused ? go.show("play", "Play") : go.show("pause", "Pause"), loud = () => { const off = m.muted || !m.volume; quiet.show(off ? "mute" : "volume", off ? "Sound on" : "Mute"); sound.value = m.muted ? 0 : m.volume; LINE(sound); if (!m.muted) localStorage.volume = m.volume; };
  on("timeupdate", draw); on("seeking", draw); on("durationchange", size); for (const e of ["play", "pause", "ended", "emptied"]) on(e, state); on("volumechange", loud); size(); state(); loud();
  at.oninput = () => { held = true; draw(); }; at.onchange = () => { held = false; m.currentTime = +at.value; }; sound.oninput = () => { m.muted = false; m.volume = +sound.value; };
  return { go, at, now, all, sound, quiet, skip: s => { m.currentTime = Math.max(0, Math.min(long() || 1e9, m.currentTime + s)); } };
}

// Films, photos and the song that plays take the whole window: the thing itself, with its name above it.
function theatre(kind, title, body, tools, onClose) {
  const box = el("dialog", { className: "popup theatre " + kind, tabIndex: -1, autofocus: true }), name = el("h2", { textContent: title }), sub = el("p", { className: "small" }), close = () => box.close(); let left;
  const scene = el("div", { className: "scene" }, ...body, el("div", { className: "topbar" }, press("back", "Back", close), el("div", { className: "grow" }, name, sub), ...tools.filter(Boolean)));
  box.append(scene); box.onclose = () => { box.remove(); left?.(); onClose?.(); }; document.body.append(box); box.showModal(); Object.assign(close, { box, scene, heading: name, sub }); left = backCloses(close); return close;
}
// Hides the name and the controls while nothing moves. still(): may they go?
function calmer(scene, still, changed = () => {}) {
  let rest; const hush = () => { scene.classList.add("quiet"); changed(); }, wake = () => { if (scene.classList.contains("quiet")) { scene.classList.remove("quiet"); changed(); } clearTimeout(rest); rest = setTimeout(() => { if (still() && !document.querySelector(".menushade")) hush(); }, 3000); };
  scene.onpointermove = scene.onfocusin = wake; return { wake, hush, end: () => clearTimeout(rest) };
}

// --- music keeps playing while you look at other pages ---
export const music = { list: [], at: 0, audio: null, bar: null, shuffle: localStorage.shuffle === "1", repeat: localStorage.repeat || "" };
export const songName = x => x.title || x.name, songBy = x => x.artist || x.album || x.folder?.split("/").at(-1) || "Unknown artist";
const covers = new Map(); addEventListener("loggedout", () => { covers.forEach(u => u && URL.revokeObjectURL(u)); covers.clear(); });
// Puts the cover of a song into an element that shows an icon until then.
export async function cover(box, x) {
  const k = id(x) + (x.pic || ""); if (!covers.has(k)) { let u = ""; try { u = URL.createObjectURL(await raw("/media/cover" + q({ path: x.path, v: x.modified + (x.pic || "") }))); } catch {} covers.set(k, u); if (covers.size > 600) { const [o, old] = covers.entries().next().value; covers.delete(o); if (old) URL.revokeObjectURL(old); } }
  const u = covers.get(k); if (u && box.song === x) { box.classList.add("pictured"); box.replaceChildren(el("img", { src: u, alt: "" })); } return u;
}
// Without a picture an album gets a colour of its own, the same everywhere.
const tint = t => { let n = 7; for (const c of t) n = (n * 31 + c.charCodeAt(0)) >>> 0; return n % 8 + 1; };
export const coverBox = (x, kind = "mini") => { const b = el("span", { className: `${kind} art hue${tint(x.album || x.folder?.split("/").at(-1) || x.name || "")}` }, icon("music")); b.song = x; return b; };
const mix = list => { const l = [...list]; for (let i = l.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [l[i], l[j]] = [l[j], l[i]]; } return l; };
export async function play(list, at) { const m = music; m.whole = list; const x = list[at]; m.list = m.shuffle ? [x, ...mix(list.filter(y => y !== x))] : [...list]; await go(m.shuffle ? 0 : at); }
// The buttons Play and Shuffle: from the first song, or mixed.
export function start(list, mixed) { const m = music; m.shuffle = mixed; localStorage.shuffle = mixed ? 1 : 0; m.audio?.dispatchEvent(new Event("modes")); return play(list, mixed ? Math.floor(Math.random() * list.length) : 0); }
// Puts songs after the one that plays now, or after all others.
export async function queue(songs, last) { const m = music; if (!m.list.length) return play(songs, 0); m.list.splice(last ? m.list.length : m.at + 1, 0, ...songs); note(`${songs.length === 1 ? songName(songs[0]) : songs.length + " songs"} ${last ? songs.length === 1 ? "plays last" : "play last" : songs.length === 1 ? "plays next" : "play next"}`); m.changed?.(); }
// Shuffle and repeat, for the bar and for the large view. Both show the same.
function modes(until) {
  const m = music, a = m.audio, names = { "": "Repeat is off", all: "Repeats everything", one: "Repeats this song" }, told = () => a.dispatchEvent(new Event("modes"));
  const mixed = press("shuffle", "Shuffle", () => { m.shuffle = !m.shuffle; localStorage.shuffle = m.shuffle ? 1 : 0; const x = m.list[m.at]; m.list = m.shuffle ? [x, ...mix(m.list.filter(y => y !== x))] : [...(m.whole || m.list)]; m.at = Math.max(0, m.list.indexOf(x)); told(); }, "rest");
  const again = press("repeat", "", () => { m.repeat = { "": "all", all: "one", one: "" }[m.repeat]; localStorage.repeat = m.repeat; told(); note(names[m.repeat]); }, "rest");
  const draw = () => { mixed.ariaPressed = String(m.shuffle); again.title = again.ariaLabel = names[m.repeat]; again.ariaPressed = String(!!m.repeat); again.classList.toggle("once", m.repeat === "one"); }; a.addEventListener("modes", draw, { signal: until }); draw(); return [mixed, again];
}
const starred = x => { const s = music.star; if (s?.show) { s.classList.toggle("lit", !!x.fav); s.title = s.ariaLabel = x.fav ? "Take off my favourites" : "Add to my favourites"; } };
const back = () => { const m = music; return m.audio.currentTime > 4 || !m.at ? void (m.audio.currentTime = 0) : go(m.at - 1); };
function build() {
  const m = music, a = m.audio = el("audio"), c = controls(a), [mixed, again] = modes(), large = t => () => nowPlaying(t); m.title = el("button", { type: "button", className: "name", title: "Show it large", onclick: large("next") }); m.art = el("span");
  m.star = session.user && !session.key ? press("star", "Add to my favourites", async () => { const x = m.list[m.at]; await favourite([x], !x.fav); m.changed?.(); }, "rest") : el("span");
  for (const n of ["play", "pause", "emptied"]) a.addEventListener(n, () => document.body.classList.toggle("paused", a.paused));
  m.bar = el("div", { id: "player" }, el("div", { className: "song" }, m.art, m.title, m.star), el("div", { className: "middle" }, el("div", { className: "keys" }, mixed, press("previous", "Previous", back), c.go, press("next", "Next", () => next(true)), again), el("div", { className: "line" }, c.now, c.at, c.all)), el("div", { className: "keys end" }, press("lyrics", "Lyrics", large("lyrics"), "rest"), press("queue", "What plays next", large("next"), "rest"), el("span", { className: "keys rest" }, c.quiet, c.sound), press("close", "Stop and close", stop)));
  let told = null; a.addEventListener("timeupdate", () => { const x = m.list[m.at]; if (x && told !== x && a.currentTime > Math.min(30, (a.duration || 60) / 2)) { told = x; if (session.user) api("POST", "/audio/played", JSON.stringify({ path: x.path })).catch(() => {}); } });
  a.onended = () => m.sleep === "song" ? (m.sleep = null, stop()) : next(false).catch(e => note(e.message, true)); a.onerror = () => { if (a.getAttribute("src")) note(`Your browser can't play ${songName(m.list[m.at])}`, true); };
  const s = navigator.mediaSession; if (s) for (const [k, f] of [["nexttrack", () => next(true)], ["previoustrack", () => go(Math.max(0, m.at - 1))], ["play", () => a.play()], ["pause", () => a.pause()], ["seekto", e => { a.currentTime = e.seekTime; }]]) try { s.setActionHandler(k, f); } catch {}
}
async function go(at) {
  const m = music, x = m.list[at]; if (!x) return; m.at = at; if (!m.audio) build(); const src = await url(x.path); if (m.list[m.at] !== x) return;
  document.body.append(m.bar); document.body.classList.add("playing"); m.title.replaceChildren(el("strong", { textContent: songName(x) }), el("span", { className: "dim small", textContent: songBy(x) })); const art = coverBox(x); art.onclick = () => nowPlaying("next"); m.art.replaceWith(art); m.art = art; starred(x); m.audio.src = src;
  const s = navigator.mediaSession, about = { title: songName(x), artist: x.artist || "", album: x.album || x.folder?.split("/").at(-1) || "" }; if (s) s.metadata = new MediaMetadata(about); cover(art, x).then(u => { if (u && s && m.list[m.at] === x) s.metadata = new MediaMetadata({ ...about, artwork: [{ src: u }] }); });
  await m.audio.play().catch(() => {}); m.changed?.(); const y = m.list[at + 1]; if (y) url(y.path).catch(() => {});
}
async function next(pressed) { const m = music; if (m.repeat === "one" && !pressed) { m.audio.currentTime = 0; return m.audio.play(); } if (m.at + 1 < m.list.length) return go(m.at + 1); if (m.repeat) return go(0); if (pressed) return; stop(); }
function stop() { const m = music; if (!m.audio) return; m.audio.pause(); m.audio.removeAttribute("src"); m.bar.remove(); document.body.classList.remove("playing"); m.list = []; m.changed?.(); }
// The song large, with what plays next and its lyrics (from a .lrc or .txt next to it).
let sleeping;
const SLEEP = [["song", "Stop after this song"], [15, "Stop in 15 minutes"], [30, "Stop in 30 minutes"], [60, "Stop in 1 hour"]];
const sleepIn = v => { const m = music; clearTimeout(sleeping); m.sleep = v || null; if (+v) sleeping = setTimeout(() => { m.sleep = null; m.audio?.pause(); }, v * 60000); note(v ? "The music stops by itself" : "Sleep timer is off"); };
function nowPlaying(tab = "next") {
  const m = music, end = new AbortController(), c = controls(m.audio, end.signal), [mixed, again] = modes(end.signal), glow = el("div", { className: "glow" }), art = el("div", { className: "bigart" }), names = el("div", { className: "bignames" }), list = el("div", { className: "upcoming" }), lines = el("div", { className: "lyrics" }), side = el("div", { className: "listside" }); let shown, seen = "", rows = [], open = true, lit = -1;
  const star = session.user && !session.key && press("star", "Favourite", async () => { const x = m.list[m.at]; await favourite([x], !x.fav); mark(x); }), mark = x => { if (star) { star.classList.toggle("lit", !!x.fav); star.title = star.ariaLabel = x.fav ? "Take off my favourites" : "Add to my favourites"; } };
  const pick = t => { tab = t; for (const b of tabs.children) b.ariaPressed = String(b.dataset.tab === t); list.hidden = t !== "next"; lines.hidden = t === "next"; lit = -1; }, tabs = el("div", { className: "segs" }, ...[["next", "Up next"], ["lyrics", "Lyrics"]].map(([k, t]) => { const b = el("button", { type: "button", textContent: t, onclick: () => pick(k) }); b.dataset.tab = k; return b; })); side.append(tabs, list, lines); pick(tab);
  const near = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { near.unobserve(e.target); cover(e.target, e.target.song); } }, { root: list, rootMargin: "200px" });
  const queued = () => { const after = m.list.slice(m.at + 1, m.at + 201); near.disconnect(); list.replaceChildren(...(after.length ? after.map(x => { const box = coverBox(x), b = el("button", { type: "button", className: "songrow" }, box, el("span", {}, el("strong", { textContent: songName(x) }), el("span", { className: "dim small", textContent: songBy(x) }))); near.observe(box); b.onclick = act(null, () => go(m.list.indexOf(x))); return el("div", { className: "keys" }, b, press("close", "Take out", () => { m.list.splice(m.list.indexOf(x), 1); })); }) : [el("p", { className: "dim", textContent: m.repeat ? "Then it starts again from the first song." : "Nothing after this song." })])); };
  async function song(x) {
    shown = x; mark(x); names.replaceChildren(el("h2", { textContent: songName(x) }), el("p", { className: "dim", textContent: [...new Set([songBy(x), x.album])].filter(Boolean).join(" · ") })); const b = coverBox(x, "shot"); art.replaceChildren(b); cover(b, x).then(u => { if (shown === x) glow.style.backgroundImage = u ? `url(${u})` : ""; }); lines.replaceChildren(); rows = []; lit = -1;
    const r = await api("GET", "/audio/lyrics" + q({ path: x.path })).catch(() => ({ lines: [] })); if (shown !== x) return; rows = r.lines.map(([t, text]) => { const p = el("p", { textContent: text || "\u266a" }); if (t != null) p.onclick = () => { m.audio.currentTime = t; }; return [t, p]; }); lines.replaceChildren(...(rows.length ? rows.map(r => r[1]) : [el("p", { className: "small", textContent: "No lyrics. Put a .lrc or .txt file with the same name next to the song." })]));
  }
  const step = () => {
    if (!open) return; const x = m.list[m.at]; if (!x) return close(); if (x !== shown) song(x); const now = m.at + "|" + m.list.length + "|" + m.list.slice(m.at, m.at + 3).map(y => y.path) + m.repeat; if (now !== seen) { seen = now; queued(); }
    if (tab === "lyrics" && rows.length && rows[0][0] != null) { const t = m.audio.currentTime; let i = -1; rows.forEach((r, k) => { if (r[0] <= t + .2) i = k; }); if (i !== lit) { rows[lit]?.[1].classList.remove("lit"); lit = i; const p = rows[i]?.[1]; for (const [, l] of rows) l.classList.toggle("lit", l === p); if (p) lines.scrollTo({ top: p.offsetTop - lines.clientHeight / 2, behavior: "smooth" }); } } setTimeout(step, 250);
  };
  const close = theatre("listen", "Now playing", [glow, el("div", { className: "hall" }, el("div", { className: "songside" }, art, el("div", { className: "keys" }, names, star || ""), el("div", { className: "line" }, c.now, c.at, c.all), el("div", { className: "keys wide" }, mixed, press("previous", "Previous", back), c.go, press("next", "Next", () => next(true)), again), el("div", { className: "keys loud" }, c.quiet, c.sound)), side)],
    [press("tv", "Play on a TV or speaker", () => cast(m.list[m.at], m.audio.currentTime, () => m.audio.pause())), press("moon", "Sleep timer", () => menu(close.box.querySelector("[title='Sleep timer']"), [...SLEEP.map(([v, text]) => ({ text, icon: String(m.sleep) === String(v) ? "tick" : "clock", run: () => sleepIn(v) })), m.sleep && { text: "Turn the timer off", icon: "close", run: () => sleepIn(null) }].filter(Boolean)))], () => { open = false; end.abort(); near.disconnect(); }); step();
}
addEventListener("loggedout", stop);

// --- TVs and speakers on the home network ---
// from: seconds to start at. started: runs once it plays there.
export async function cast(x, from = 0, started) {
  const body = el("div", { className: "gap" }); let open = true; const close = popup("Play on a TV or speaker", body, [], () => { open = false; }); close.box.classList.add("small-popup");
  async function find() {
    body.replaceChildren(el("p", { textContent: "Looking for TVs and speakers" }), el("span", { className: "meter moving" }, el("i"))); let r; try { r = await api("GET", "/cast?look=1"); } catch (e) { r = { devices: [], error: e.message }; } if (!open) return;
    body.replaceChildren(...(r.devices.length ? r.devices.map(d => { const b = el("button", { type: "button", className: "do" }, icon("tv"), el("span", {}, d.name, d.about && el("div", { className: "dim small", textContent: d.about }))); b.onclick = act(b, async () => { await api("POST", `/cast/${d.id}/play`, JSON.stringify({ path: x.path, at: from })); started?.(); remote(d); }); return b; }) : [el("p", { textContent: r.error || "Nothing found." }), el("p", { className: "dim", textContent: "Turn the TV on, on the same network. For Chromecast and Apple TV, use your browser's cast or AirPlay button." })]), el("div", { className: "row" }, button("Search again", find)));
  }
  function remote(d) {
    const what = a => api("POST", `/cast/${d.id}/${a}`), at = slide("Position", 1, 1), now = el("span", { className: "num" }), all = el("span", { className: "num" }), word = el("p", { className: "dim", role: "status", textContent: "Starting" }); let state = "loading", held = false, busy = 0;
    const jump = s => { busy = Date.now() + 2500; at.value = s; LINE(at); now.textContent = clock(s); return api("POST", `/cast/${d.id}/seek`, JSON.stringify({ at: s })); }, flip = press("pause", "Pause", async () => { await what(state === "playing" ? "pause" : "resume"); await look(); }, "big");
    at.oninput = () => { held = true; LINE(at); now.textContent = clock(at.value); }; at.onchange = act(null, async () => { held = false; await jump(+at.value); });
    const line = el("div", { className: "line" }, now, at, all); body.replaceChildren(el("p", {}, el("strong", { textContent: songName(x) })), word, line, el("div", { className: "keys" }, press("rewind", "Back 10 seconds", () => jump(Math.max(0, +at.value - 10))), flip, press("forward", "Ahead 10 seconds", () => jump(+at.value + 10))), el("div", { className: "row" }, button("Stop", async () => { await what("stop"); close(); }), el("span", { className: "dim small grow", textContent: "You can close this. The TV keeps playing." })));
    async function look() { const s = await api("GET", "/cast/" + d.id); state = s.state; word.textContent = { playing: "Playing on ", paused: "Paused on ", loading: "Starting on ", stopped: "Stopped on " }[state] + d.name; state === "playing" ? flip.show("pause", "Pause") : flip.show("play", "Play"); line.hidden = !s.length; if (!held && Date.now() > busy) { at.max = s.length || 1; at.value = s.at; LINE(at); now.textContent = clock(s.at); all.textContent = clock(s.length); } }
    (async () => { while (open && body.contains(word)) { if (!document.hidden) try { await look(); } catch (e) { word.textContent = e.message; } await new Promise(r => setTimeout(r, 2000)); } })();
  }
  await find();
}
// A small file that VLC and other players open. The address inside works for some hours.
export async function openInVlc(x) { const u = URL.createObjectURL(new Blob([`#EXTM3U\n#EXTINF:-1,${x.name}\n${new URL(await url(x.path), location.href)}\n`], { type: "audio/x-mpegurl" })); el("a", { href: u, download: x.name + ".m3u" }).click(); setTimeout(() => URL.revokeObjectURL(u), 60000); note("Open the small file that was just saved. VLC then plays the video from the box."); }

// The Back button of a phone closes the photo or video, instead of leaving the page behind it. Gives what to run when it closes.
function backCloses(close) {
  let back = false; const pop = () => { back = true; close(); }; history.pushState({ over: 1 }, ""); addEventListener("popstate", pop);
  return () => { removeEventListener("popstate", pop); if (!back && history.state?.over) history.back(); };
}
// The video player. Keys: space, arrows, F full screen, M sound, C subtitles, N next.
export async function watch(x, done = () => {}) {
  stop(); const v = el("video", { autoplay: true, playsInline: true }), c = controls(v), extra = el("div", { className: "upnext", hidden: true }), wheel = el("i", { className: "wheel", hidden: true }); v.setAttribute("x-webkit-airplay", "allow");
  let saved = 0, turn = 0, beside = {}, subs = [], vtt, count, ready = false, over = false;
  const keep = async last => { if (ready && v.duration > 0 && v.currentTime > 0) { saved = Date.now(); const at = v.currentTime; await api("POST", "/media/position", JSON.stringify({ path: x.path, at, length: v.duration, done: !!last })).catch(() => {}); } };
  const speed = el("select", { ariaLabel: "Speed", title: "Speed" }, ...[.5, .75, 1, 1.25, 1.5, 1.75, 2].map(n => el("option", { value: n, textContent: n + "×" }))); speed.value = "1"; speed.onchange = () => { v.playbackRate = v.defaultPlaybackRate = +speed.value; };
  const words = el("select", { ariaLabel: "Subtitles", title: "Subtitles", hidden: true }); words.onchange = act(null, () => { localStorage.subtitles = words.value === "" ? "off" : "on"; return subtitle(); });
  const before = press("previous", "Previous video", () => swap(beside.previous)), after = press("next", "Next video", () => swap(beside.next));
  const full = () => { if (document.fullscreenElement) document.exitFullscreen(); else if (close.scene.requestFullscreen) close.scene.requestFullscreen().catch(() => {}); else v.webkitEnterFullscreen?.(); };
  const bar = el("div", { className: "vbar" }, el("div", { className: "line" }, c.at), el("div", { className: "keys" }, before, c.go, after, press("rewind", "Back 10 seconds", () => c.skip(-10)), press("forward", "Ahead 10 seconds", () => c.skip(10)), c.quiet, c.sound, el("span", { className: "vtime" }, c.now, " / ", c.all), el("span", { className: "grow" }), words, speed, document.pictureInPictureEnabled && press("pip", "Small window that stays on top", () => document.pictureInPictureElement ? document.exitPictureInPicture() : v.requestPictureInPicture(), "rest"), press("full", "Full screen", full)));
  async function subtitle() {
    v.querySelectorAll("track").forEach(t => t.remove()); if (vtt) URL.revokeObjectURL(vtt); vtt = null; if (words.value === "") return; const mine = turn, b = await raw("/media/subtitles" + q({ path: x.path, n: words.value })); if (mine !== turn || over) return;
    vtt = URL.createObjectURL(new Blob([b], { type: "text/vtt" })); const t = el("track", { kind: "subtitles", label: subs[words.value], src: vtt, default: true }); v.append(t); t.track.mode = "showing"; t.onload = lift;
  }
  const lift = () => { const up = !close.scene.classList.contains("quiet"); for (const t of v.textTracks) for (const c of t.cues || []) { c.snapToLines = true; c.line = up ? -4 : "auto"; } };  // above the controls
  function calm() { clearInterval(count); extra.hidden = true; }
  async function open(y) {
    const mine = ++turn; x = y; ready = false; calm(); beside = {}; before.hidden = after.hidden = true; words.hidden = true; words.value = ""; v.querySelectorAll("track").forEach(t => t.remove()); close.heading.textContent = x.name; v.hidden = bar.hidden = false; close.scene.querySelector(".cant")?.remove(); wheel.hidden = false;
    if (x.at == null) x.at = (await api("GET", "/media/position" + q({ path: x.path })).catch(() => ({}))).at; const src = await url(x.path); if (mine !== turn || over) return; seen(x.path); v.src = src; v.playbackRate = +speed.value;
    api("GET", "/media/next" + q({ path: x.path })).then(r => { if (mine === turn) { beside = r; before.hidden = !r.previous; after.hidden = !r.next; } }).catch(() => {});
    api("GET", "/media/subtitles" + q({ path: x.path, list: 1 })).then(r => { if (mine !== turn) return; subs = r.subtitles; words.hidden = !subs.length; words.replaceChildren(el("option", { value: "", textContent: "No subtitles" }), ...subs.map((s, i) => el("option", { value: i, textContent: s }))); words.value = subs.length && localStorage.subtitles !== "off" ? "0" : ""; return subtitle(); }).catch(() => {});
  }
  async function swap(y) { if (!y) return; await keep(true); await open(y); }
  v.onloadedmetadata = () => { if (x.at && x.at < v.duration - 5) v.currentTime = x.at; ready = true; }; v.ontimeupdate = () => { if (Date.now() - saved > 15000) keep(); }; v.onpause = () => { keep(); still.wake(); };
  v.onwaiting = () => { wheel.hidden = false; }; v.onplaying = v.oncanplay = () => { wheel.hidden = true; }; v.addEventListener("play", () => { calm(); still.wake(); });
  v.onerror = () => { if (v.getAttribute("src")) { v.hidden = bar.hidden = wheel.hidden = true; const b = cant(x); b.classList.add("cant"); close.scene.append(b); still.wake(); } };
  v.onended = async () => {
    await keep(true); const y = beside.next; if (!y || over) return still.wake(); let n = 8; const text = el("span"), say = () => { text.textContent = `Next in ${n}: `; }; say();
    extra.replaceChildren(el("p", {}, text, el("strong", { textContent: y.name })), el("div", { className: "row" }, button("Play now", () => swap(y), "main"), button("Not now", calm))); extra.hidden = false; still.wake(); count = setInterval(() => { if (document.hidden) return; if (--n > 0) return say(); swap(y).catch(e => note(e.message, true)); }, 1000);
  };
  let tap; v.onclick = () => { if (matchMedia("(pointer: coarse)").matches) return close.scene.classList.contains("quiet") ? still.wake() : still.hush(); clearTimeout(tap); tap = setTimeout(() => c.go.click(), 200); }; v.ondblclick = e => { clearTimeout(tap); full(); };
  const keys = e => {
    if (over || e.metaKey || e.ctrlKey || e.altKey || [...document.querySelectorAll("dialog[open]")].at(-1) !== close.box) return; const t = e.target, k = e.key.toLowerCase(); if (t.tagName === "SELECT" || t.type === "range" && k.startsWith("arrow") || t.tagName === "BUTTON" && (k === " " || k === "enter")) return;
    const f = { " ": () => c.go.click(), k: () => c.go.click(), arrowleft: () => c.skip(-10), arrowright: () => c.skip(10), arrowup: () => { v.volume = Math.min(1, v.volume + .1); }, arrowdown: () => { v.volume = Math.max(0, v.volume - .1); }, f: full, m: () => c.quiet.click(), n: () => { if (beside.next) after.click(); }, p: () => { if (beside.previous) before.click(); }, c: () => { if (subs.length) { words.value = words.value === "" ? "0" : ""; words.onchange(); } } }[k]; if (f) { e.preventDefault(); f(); still.wake(); }
  }; addEventListener("keydown", keys);
  const close = theatre("cinema", x.name, [v, wheel, extra, bar], [press("tv", "Play on a TV", () => cast(x, v.currentTime || 0, () => v.pause())), dots("More for this video", () => [v.webkitShowPlaybackTargetPicker && { text: "AirPlay", icon: "tv", run: () => v.webkitShowPlaybackTargetPicker() }, { text: "Open in VLC", icon: "outside", run: () => openInVlc(x) }, { text: "Download", icon: "down", run: () => save(x) }].filter(Boolean))],
    async () => { over = true; turn++; removeEventListener("keydown", keys); still.end(); calm(); const end = keep(true); v.pause(); v.removeAttribute("src"); v.load(); if (vtt) URL.revokeObjectURL(vtt); await end; done(); });
  const still = calmer(close.scene, () => !v.paused && !document.activeElement?.closest("select"), lift); still.wake(); await open(x);
}
export const cant = x => el("div", { className: "gap" }, el("p", { textContent: "Your browser can't play this kind of file, and the box is too slow to convert it." }), el("p", { className: "dim", textContent: "It should play in VLC, and many TVs can play it too." }), el("div", { className: "row" }, button("Open in VLC", () => openInVlc(x), "main"), button("Play on TV", () => cast(x)), button("Download", () => save(x))));

// Photos over the whole window. The next one is fetched ahead, so it is there at once.
export function look(list, x, done) {
  let changed = false, timer = 0, at = Math.max(0, list.indexOf(x)), turn = 0, from = null; const frame = el("div", { className: "frame" }), ready = new Map(), step = d => act(null, () => show(at + d))();
  const get = i => { i = (i + list.length) % list.length; if (!ready.has(i)) { const img = el("img", { alt: list[i].name }); ready.set(i, url(list[i].path).then(u => { img.src = u; return img.decode().catch(() => { throw Error("Your browser can't show this photo. Download it to open it."); }).then(() => img); })); ready.get(i).catch(() => {}); if (ready.size > 8) ready.delete(ready.keys().next().value); } return ready.get(i); };
  const show = async i => {
    at = (i + list.length) % list.length; const y = list[at], mine = ++turn, quick = small.get(id(y)); frame.classList.remove("zoomed"); mark(y); close.heading.textContent = y.when ? date(y.when) : y.name; close.sub.textContent = [y.when && y.guess && "date is a guess", y.when && y.name, where(y), list.length > 1 && `${at + 1} of ${list.length}`].filter(Boolean).join(" · ");
    const first = setTimeout(() => { if (mine === turn && quick) frame.replaceChildren(el("img", { src: quick, alt: "", className: "soft" })); }, 60);
    try { const img = await get(at); if (mine === turn) { frame.replaceChildren(img); if (!timer) seen(y.path); } } finally { clearTimeout(first); } if (list.length > 1 && mine === turn) { get(at + 1).catch(() => {}); get(at - 1).catch(() => {}); }
  };
  const run = on => { clearInterval(timer); timer = on ? setInterval(() => { if (!document.hidden) show(at + 1).catch(() => {}); }, 5000) : 0; slides.show(on ? "pause" : "play", on ? "Stop the slideshow" : "Slideshow"); if (on) still.wake(); };
  const slides = press("play", "Slideshow", () => { const on = !timer; run(on); if (on) close.scene.requestFullscreen?.().catch(() => {}); else if (document.fullscreenElement) document.exitFullscreen(); });
  const fav = x.when != null && session.user && !session.key && press("star", "Favourite", async () => { const y = list[at]; await favourite([y], !y.fav); changed = true; if (y === list[at]) mark(y); }), mark = y => { if (fav) { fav.classList.toggle("lit", !!y.fav); fav.title = fav.ariaLabel = y.fav ? "Remove from favourites" : "Add to favourites"; } };
  const away = async () => { if (timer) run(false); const y = list[at]; if (!(await remove([y])).length) return; changed = true; list.splice(list.indexOf(y), 1); ready.clear(); if (!list.length) return close(); await show(Math.min(at, list.length - 1)); };
  const keys = e => { if ([...document.querySelectorAll("dialog[open]")].at(-1) !== close.box) return; const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { e.preventDefault(); step(d); } else if (e.key === "Delete" || e.key === "Backspace") act(null, away)(); }; addEventListener("keydown", keys);
  frame.ondblclick = () => frame.classList.toggle("zoomed");
  frame.ontouchstart = e => { from = e.touches.length === 1 && !frame.classList.contains("zoomed") ? e.touches[0].clientX : null; }; frame.ontouchend = e => { if (from == null) return; const d = e.changedTouches[0].clientX - from; from = null; if (Math.abs(d) > 50) step(d < 0 ? 1 : -1); };
  const many = list.length > 1, close = theatre("gallery", "", [frame, many ? press("back", "Previous", () => show(at - 1), "turner") : "", many ? press("back", "Next", () => show(at + 1), "turner fore") : ""],
    [fav, many && slides, press("tv", "Play on a TV", () => cast(list[at])), press("down", "Download", () => save(list[at])), press("trash", "Delete", away)], () => { turn++; still.end(); clearInterval(timer); removeEventListener("keydown", keys); if (changed) done?.(); });
  const still = calmer(close.scene, () => !!timer); close.scene.onfullscreenchange = () => { if (!document.fullscreenElement && timer) run(false); }; return show(at);
}
