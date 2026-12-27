// The shared UI kit. Every page is built from these pieces, so they all look and behave the same.
const $ = id => document.getElementById(id);
const session = { token: localStorage.token || "", user: "", admin: false, onLogout: () => {} };
export { session };
const who = () => session.token ? { Authorization: "Bearer " + session.token } : { "X-App": "1" };  // the ready-made apps use this file too, without a token

// el("div", { className: "row" }, child, "text", ...). Text is always inserted as text, never as HTML.
export const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null && k !== false)); return e; };

let noteTimer, away = false;  // away: an app that plays on while VoidCloud shows another page
// more: ["Undo", fn] adds a button to it.
export function note(text, bad, more) {
  $("note").replaceChildren(text, ...(more ? [button(more[0], async () => { $("note").hidden = true; await more[1](); }, "link")] : [])); $("note").className = bad ? "bad" : ""; $("note").hidden = false;
  clearTimeout(noteTimer); noteTimer = setTimeout(() => $("note").hidden = true, bad || more ? 8000 : 3500);
}

const sentence = t => t && t[0].toUpperCase() + t.slice(1);
// The box went away: one quiet line that stays until it is back, however many things asked for it. Then the page is drawn again.
let gone = false;
function offline() {
  if (gone || document.body.classList.contains("app")) return; gone = true; const line = el("div", { id: "offline", role: "status" }, el("i", { className: "lamp off" }), "Can't reach the box. Trying again."), start = Date.now(); let shown = false;
  const again = async () => {
    try { if ((await fetch("/health", { cache: "no-store", signal: AbortSignal.timeout?.(6000) })).ok) { gone = false; line.remove(); if (shown) { note("The box is back"); dispatchEvent(new Event("boxback")); } return; } } catch {}
    if (!shown) { shown = true; document.body.append(line); } if (Date.now() - start > 60000) line.lastChild.textContent = "Still can't reach the box. Is its light on, and are you on your home network?"; setTimeout(again, 3000);
  };
  setTimeout(again, 700);
}
// Mistakes in the page itself go into the list of problems on the System page, so nobody has to open the browser's console.
let told = 0;
export function report(where, e) { if (!session.token || told++ > 4 || !e || e.lost || e.code) return; fetch("/problems", { method: "POST", headers: who(), body: JSON.stringify({ where, text: String(e.message || e).slice(0, 300), detail: String(e.stack || "").slice(0, 2000) }) }).catch(() => {}); }
addEventListener("error", e => e.error && report(location.hash || "Page", e.error)); addEventListener("unhandledrejection", e => report(location.hash || "Page", e.reason));

// Talk to the box: await api("POST", "/apps/hello/stop"). Throws an Error with a readable message.
export async function api(method, path, body) {
  let r;
  try { r = await fetch(path, { method, body, headers: who() }); } catch { offline(); throw Object.assign(Error("Can't reach the box"), { lost: true }); }
  const data = (r.headers.get("Content-Type") || "").startsWith("application/json") ? await r.json() : await r.text();
  if (r.status === 401) session.onLogout();
  if (!r.ok) throw Object.assign(Error(sentence(data.error || "Request failed")), { code: r.status });
  return data;
}
// Show the last known answer at once, then the new one: await live("/apps", draw). Draws again only when something changed.
const known = new Map(); addEventListener("loggedout", () => known.clear());
export async function live(path, draw) {
  const show = (data, text) => { if (draw.shown !== text) { draw.shown = text; draw(data); } }, old = known.get(path); if (old && draw.shown === undefined) show(old.data, old.text);
  const data = await api("GET", path), text = JSON.stringify(data); known.set(path, { text, data }); show(data, text); return data;
}
// Old drives can hold names that are not proper text. They arrive with a stand-in for each odd byte, and must go back exactly the same.
const PARTS = /[\ud800-\udbff][\udc00-\udfff]|[\ud800-\udfff]|[^\ud800-\udfff]+/g, enc = s => (String(s).match(PARTS) || []).map(m => m.length === 1 && m >= "\udc80" && m <= "\udcff" ? "%" + (m.charCodeAt(0) - 0xdc00).toString(16) : /^[\ud800-\udfff]$/.test(m) ? "%EF%BF%BD" : encodeURIComponent(m)).join("");
export const q = values => "?" + Object.entries(values).map(([k, v]) => enc(k) + "=" + enc(v)).join("&");
export const toHash = s => encodeURIComponent((String(s).match(PARTS) || []).map(m => /^[\ud800-\udfff]$/.test(m) ? "\ufdd0" + m.charCodeAt(0).toString(16) : m).join(""));
export const fromHash = s => { try { return decodeURIComponent(s).replace(/\ufdd0([0-9a-f]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16))); } catch { return s; } };
// Upload with progress. XMLHttpRequest because fetch can't report it.
// progress(bytes sent). To cancel, pass a signal from an AbortController.
export const upload = (path, file, progress, signal) => new Promise((ok, fail) => {
  const x = new XMLHttpRequest(); x.open("PUT", path); for (const [k, v] of Object.entries(who())) x.setRequestHeader(k, v);
  x.upload.onprogress = e => progress?.(e.loaded); signal?.addEventListener("abort", () => x.abort()); x.onabort = () => fail(Error("Cancelled"));
  x.onerror = () => fail(Object.assign(Error("The upload was interrupted"), { lost: true }));
  x.onload = () => { let b = {}; try { b = JSON.parse(x.responseText); } catch {} if (x.status === 401) session.onLogout(); x.status === 200 ? ok(b) : fail(Object.assign(Error(sentence(b.error || "Upload failed")), { code: x.status })); };
  x.send(file);
});

// A progress bar at the bottom of the page while fn runs: await work("Installing", async step => { step(0.4, "Copying"); step(null, "Starting"); }).
// step(part, text): part goes from 0 to 1. Use null when nobody can know how far it is: the bar then just moves.
// stop: adds a Stop button that calls it.
export async function work(text, fn, stop) {
  const label = el("span", { className: "grow", textContent: text }), clock = el("span", { className: "num" }), fill = el("i"), bar = el("span", { className: "meter moving", role: "progressbar", ariaLabel: text }, fill), row = el("div", { className: "job" }, el("div", { className: "row" }, label, clock, stop && button("Stop", stop)), bar), start = Date.now();
  let box = $("works"); if (!box) document.body.append(box = el("div", { id: "works" }));
  const show = setTimeout(() => box.append(row), 250), tick = setInterval(() => { const s = Math.floor((Date.now() - start) / 1000); if (s > 2) clock.textContent = s < 60 ? s + "s" : `${Math.floor(s / 60)}m ${s % 60}s`; }, 500);
  const step = (part, t) => { if (t) { label.textContent = t; bar.ariaLabel = t; } const known = part != null; bar.classList.toggle("moving", !known); fill.style.width = known ? Math.max(0, Math.min(1, part)) * 100 + "%" : ""; known ? bar.setAttribute("aria-valuenow", Math.round(part * 100)) : bar.removeAttribute("aria-valuenow"); };
  try { return await fn(step); } finally { clearTimeout(show); clearInterval(tick); row.remove(); }
}

// Wrap an action: its button is off and shows a small moving bar while it runs, and errors are shown.
// doing: "Restarting hello" also shows the bigger bar with that text. fn then gets step, see work().
export const act = (button, fn, doing) => async e => {
  e?.preventDefault(); let slow; if (button) { button.disabled = true; slow = setTimeout(() => button.classList.add("busy"), 250); }
  try { await (doing ? work(doing, fn) : fn()); } catch (err) { note(err.message, true); if (!(err instanceof Error) || err.constructor !== Error) report(location.hash || "Page", err); } finally { clearTimeout(slow); if (button) { button.disabled = false; button.classList.remove("busy"); } }
};
export const button = (text, fn, kind = "", doing) => { const b = el("button", { type: "button", textContent: text, className: kind }); b.onclick = act(b, fn, doing); return b; };
export const wait = ms => new Promise(r => setTimeout(r, ms));
// Repeat while the page is visible. For the ready-made apps; pages of VoidCloud use ctx.every.
export function every(ms, fn) { const run = async () => { if (!document.hidden && !away) try { await fn(); } catch {} setTimeout(run, ms); }; setTimeout(run, ms); }
// Browsers only allow the modern clipboard on encrypted pages, so this uses the old way.
export function copyText(text) {
  const t = el("textarea", { value: text, className: "away" }); ([...document.querySelectorAll("dialog[open]")].at(-1) || document.body).append(t); t.select(); const ok = document.execCommand("copy"); t.remove(); note(ok ? "Copied" : "Your browser didn't allow copying", !ok);
}

// await ask("Delete it?", "Delete") gives true or false. With input: gives the text or false.
export function ask(text, okText, input, type = "text", mayBeEmpty = false) {
  const box = $("askinput"); $("asktext").textContent = text; $("askok").textContent = okText;
  box.type = type; box.autocomplete = type === "password" ? "new-password" : "off"; box.hidden = input == null; box.required = input != null && !mayBeEmpty; box.value = input || ""; $("ask").showModal(); if (input) box.select();
  return new Promise(done => {
    const end = answer => { $("ask").close(); done(answer); };
    $("askform").onsubmit = e => { e.preventDefault(); end(input == null ? true : type === "password" ? box.value : box.value.trim()); };
    $("askno").onclick = () => end(false); $("ask").oncancel = e => { e.preventDefault(); end(false); };
  });
}

// A window over the page: const close = popup("Title", content, button, ...). onClose runs however it is closed.
export function popup(title, body, buttons = [], onClose) {
  const box = el("dialog", { className: "popup", tabIndex: -1, autofocus: true }), close = () => box.close();
  box.append(el("div", { className: "head" }, el("h2", { textContent: title }), ...buttons, button("Close", close)), body);
  box.onclose = () => { box.remove(); onClose?.(); }; document.body.append(box); box.showModal(); close.box = box; pull(box, close); return close;
}
// On a phone a window comes up from below, and goes when you pull its top down.
function pull(box, close) {
  let from = null, far = 0; const top = box.firstChild;
  top.addEventListener("touchstart", e => { from = small() && e.touches.length === 1 && !box.classList.contains("theatre") ? e.touches[0].clientY : null; far = 0; }, { passive: true });
  top.addEventListener("touchmove", e => { if (from == null) return; far = Math.max(0, e.touches[0].clientY - from); box.style.transform = `translateY(${far}px)`; }, { passive: true });
  for (const n of ["touchend", "touchcancel"]) top.addEventListener(n, () => { if (from == null) return; from = null; if (far > 90 && n === "touchend") close(); else box.style.transform = ""; });
}
export const small = () => matchMedia("(max-width: 720px)").matches;
// Hold a finger on something. It is not a tap then, and moving the finger is scrolling.
export function hold(node, run) {
  let timer, x, y, held = false; const stop = () => clearTimeout(timer);
  node.addEventListener("touchstart", e => { stop(); held = false; if (e.touches.length > 1 || e.target.closest(".ib, input")) return; [x, y] = [e.touches[0].clientX, e.touches[0].clientY]; timer = setTimeout(() => { held = true; navigator.vibrate?.(12); run(); }, 450); }, { passive: true });
  node.addEventListener("touchmove", e => { if (Math.hypot(e.touches[0].clientX - x, e.touches[0].clientY - y) > 10) stop(); }, { passive: true });
  node.addEventListener("touchend", e => { stop(); if (held) e.preventDefault(); }); node.addEventListener("touchcancel", stop);
  node.addEventListener("click", e => { if (held) { held = false; e.preventDefault(); e.stopImmediatePropagation(); } }, true); return node;
}
// A quick stroke to the side: run(1) for the next, run(-1) for the one before.
export function swipe(node, run) {
  let at = null; node.addEventListener("touchstart", e => { at = e.touches.length === 1 ? [e.touches[0].clientX, e.touches[0].clientY, Date.now()] : null; }, { passive: true });
  node.addEventListener("touchend", e => { if (!at) return; const x = e.changedTouches[0].clientX - at[0], y = e.changedTouches[0].clientY - at[1], t = Date.now() - at[2]; at = null; if (Math.abs(x) > 50 && Math.abs(x) > 2 * Math.abs(y) && t < 700 && (window.visualViewport?.scale || 1) < 1.05) run(x < 0 ? 1 : -1); }, { passive: true });
}

export const bytes = n => { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1000 && i < 4) { n /= 1000; i++; } return (i && n < 10 ? n.toFixed(1) : Math.round(n)) + " " + u[i]; };
export const date = s => new Date(s * 1000).toLocaleDateString();
export const time = s => new Date(s * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
export const ago = s => { const m = Math.round((Date.now() / 1000 - s) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : date(s); };

export const head = (title, ...actions) => el("div", { className: "head" }, el("h1", { textContent: title }), ...actions);
export const section = (title, ...kids) => el("section", {}, title && el("h2", { textContent: title }), ...kids);
export const item = (name, ...kids) => { const n = el("div", { className: "name" }); n.append(name); return el("div", { className: "item" }, n, ...kids); };
export const empty = text => el("p", { className: "dim empty", textContent: text });
export const num = text => el("span", { className: "num", textContent: text });
// A round gauge: ring(.28, "28%", "Memory", "plenty left"). Turns red when nearly full.
export const ring = (part, value, name, info) => {
  const N = "http://www.w3.org/2000/svg", s = document.createElementNS(N, "svg"), p = Math.max(0, Math.min(1, part)); s.setAttribute("viewBox", "0 0 80 80"); s.setAttribute("aria-hidden", "true");
  for (const [c, n] of [["track", 100], [p > .9 ? "full" : "fill", p * 100]]) { const o = document.createElementNS(N, "circle"); for (const [k, v] of Object.entries({ cx: 40, cy: 40, r: 35, pathLength: 100, class: c, "stroke-dasharray": `${n} 100` })) o.setAttribute(k, v); s.append(o); }
  return el("div", { className: "ring" }, el("div", { className: "dial" }, s, el("b", { textContent: value })), el("span", { textContent: name }), el("small", { className: "dim", textContent: info || "" }));
};
export const panel = (title, ...kids) => el("section", { className: "panel" }, title && el("h2", { textContent: title }), ...kids);
// One short line. What only some people want to know comes after a | and shows when they press the i.
export const brief = (text, cls = "dim small") => {
  const [short, long] = text.split("|"), p = el("span", { className: "brief " + cls }, short); if (!long) return p;
  const more = el("span", { className: "long", hidden: true, textContent: long }), b = el("button", { type: "button", className: "info", ariaLabel: "More about this", title: "More about this", textContent: "i" });
  b.setAttribute("aria-expanded", false); b.onclick = e => { e.preventDefault(); more.hidden = !more.hidden; b.setAttribute("aria-expanded", !more.hidden); }; p.append(" ", b, more); return p;
};
// An on/off switch with a label. change(on) may fail: then it flips back.
export const toggle = (label, on, change, help) => { const i = el("input", { type: "checkbox", className: "switch", checked: on, role: "switch" }); i.onchange = async () => { i.disabled = true; try { await change(i.checked); } catch (e) { i.checked = !i.checked; note(e.message, true); } finally { i.disabled = false; } }; return el("label", { className: "toggle" }, el("span", { className: "grow" }, label, help && brief(help)), i); };
// What happened lately: rows of [time, kind, text]
export const diary = rows => el("ol", { className: "diary" }, ...rows.map(([t, kind, text]) => el("li", { className: "was-" + kind }, el("span", { textContent: text }), el("small", { className: "dim", textContent: ago(t) }))));
export const meter = (part, label) => { const i = el("i"); i.style.width = Math.max(0, Math.min(100, part * 100)) + "%"; const m = el("span", { className: "meter", role: "meter", ariaLabel: label, ariaValueNow: Math.round(part * 100), ariaValueMin: 0, ariaValueMax: 100 }, i); return m; };
export const stat = (name, value, detail, part) => el("div", {}, el("small", { textContent: name }), el("b", { textContent: value }), el("small", { textContent: detail || "" }), part != null && meter(part, name));
const WORDS = { running: "On", stopped: "Off", off: "Off", failed: "Has a problem", starting: "Starting", asleep: "Asleep", stopping: "Stopping", installing: "Installing" };
export const state = s => el("span", { className: "state " + (s === "running" ? "ok" : s === "failed" ? "bad" : ""), textContent: WORDS[s] || s });
// A part that starts closed: detail("More options", content, ...).
export const detail = (title, ...kids) => el("details", { className: "more" }, el("summary", { textContent: title }), ...kids);
export const appLink = a => `#/apps/${a.name}/open`;
// The address for a phone, a bookmark or another tab. It asks for your VoidCloud login if it doesn't know you yet.
export const appUrl = a => `http://${location.hostname}:${a.port}/`;
// A square with an icon and a name. outside: opens in its own tab.
export const tile = (picture, name, href, outside) => el("a", { className: "app", href, ...(outside ? { target: "_blank", rel: "noreferrer" } : {}) }, picture.classList.contains("appicon") ? picture : el("span", { className: "appicon" }, picture), el("span", { textContent: name }));

// A text box for output that keeps following the end, unless you scroll up.
export function output(text = "") {
  const pre = el("pre", { tabIndex: 0, textContent: text });
  pre.show = t => { const end = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 30; if (pre.textContent !== t) { pre.textContent = t; if (end) pre.scrollTop = pre.scrollHeight; } };
  return pre;
}

// One line over time. points: [[unix time, value], ...]. Hover, touch or arrow keys show exact values.
// The scale is 0 to max. Without max it follows the highest value.
export function chart(title, format = v => v + "%", max = 100, day = null) {
  const when = day || time;
  const NS = "http://www.w3.org/2000/svg", H = 140, top = 8, bottom = 20, right = max ? 34 : 62;
  const s = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const svg = s("svg", { role: "img", tabindex: 0 }), tip = el("div", { className: "tip", hidden: true }), now = el("span", { className: "dim small" });
  const box = el("div", { className: "chart" }, el("div", { className: "head" }, el("h2", { textContent: title }), now), svg, tip);
  let pts = [], W = 0, at = -1, high = max || 1;
  const X = t => (t - pts[0][0]) / Math.max(1, pts.at(-1)[0] - pts[0][0]) * (W - right), Y = v => top + (1 - v / high) * (H - top - bottom);
  const cross = s("line", { class: "cross", y1: top, y2: H - bottom }), dot = s("circle", { r: 4 });
  function point(i) {
    at = i; const on = i >= 0 && i < pts.length; tip.hidden = !on; for (const m of [cross, dot]) m.style.display = on ? "" : "none"; if (!on) return;
    const [t, v] = pts[i], x = X(t); cross.setAttribute("x1", x); cross.setAttribute("x2", x); dot.setAttribute("cx", x); dot.setAttribute("cy", Y(v));
    tip.textContent = `${format(v)} at ${when(t)}`; tip.style.left = Math.max(0, Math.min(W - tip.offsetWidth, x - tip.offsetWidth / 2)) + "px";
  }
  function draw() {
    W = svg.clientWidth; if (!W) return; svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.replaceChildren();
    high = max || Math.max(1, ...pts.map(p => p[1])) * 1.1; for (const v of [0, high / 2, high]) { svg.append(s("line", { class: "grid", x1: 0, x2: W - right, y1: Y(v), y2: Y(v) })); const l = s("text", { x: W - right + 6, y: Y(v) + 4 }); l.textContent = format(Math.round(v)); svg.append(l); }
    if (pts.length < 2) { now.textContent = "Collecting data"; return; }
    const peak = Math.max(...pts.map(p => p[1])); now.textContent = `now ${format(pts.at(-1)[1])}, peak ${format(peak)}`;
    svg.setAttribute("aria-label", `${title} from ${when(pts[0][0])} to ${when(pts.at(-1)[0])}: now ${format(pts.at(-1)[1])}, peak ${format(peak)}`);
    svg.append(s("path", { class: "mark", d: pts.map(([t, v], i) => (i ? "L" : "M") + X(t).toFixed(1) + " " + Y(v).toFixed(1)).join("") }));
    const a = s("text", { x: 0, y: H - 4 }), b = s("text", { x: W - right, y: H - 4, "text-anchor": "end" }); a.textContent = when(pts[0][0]); b.textContent = when(pts.at(-1)[0]); svg.append(a, b, cross, dot); point(at);
  }
  svg.onpointermove = e => { if (pts.length < 2) return; const x = e.clientX - svg.getBoundingClientRect().left; let i = pts.findIndex(p => X(p[0]) >= x); if (i < 0) i = pts.length - 1; if (i > 0 && x - X(pts[i - 1][0]) < X(pts[i][0]) - x) i--; point(i); };
  svg.onpointerleave = svg.onblur = () => point(-1);
  svg.onkeydown = e => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (d && pts.length > 1) { e.preventDefault(); point(Math.max(0, Math.min(pts.length - 1, (at < 0 ? pts.length : at) + d))); } };
  new ResizeObserver(draw).observe(svg);
  box.set = p => { pts = p; draw(); };
  return box;
}

// An app of VoidCloud can ask for the whole screen of a phone, such as while you read a book.
export let whole = () => {};
// The ready-made apps: they take over the colours chosen in VoidCloud, and VoidCloud knows when one is playing something.
if (document.body.classList.contains("app")) {
  const inside = parent !== window, tell = what => inside && parent.postMessage({ voidcloud: what }, "*");
  document.body.classList.toggle("framed", inside); let was = false;
  session.onLogout = () => { if (inside) return tell("login"); if (Date.now() - (sessionStorage.again || 0) > 15000) { sessionStorage.again = Date.now(); location.reload(); } };
  addEventListener("message", e => { const d = e.data?.voidcloud; if (!inside || e.source !== parent || !d) return; if (typeof d.away === "boolean") away = d.away; if (d.look) { localStorage.theme = String(d.look.theme); localStorage.accent = String(d.look.accent); window.applyTheme?.(); } });
  const listen = () => { const on = [...document.querySelectorAll("audio")].some(a => !a.paused && !a.ended && a.getAttribute("src")); if (on !== was) { was = on; tell(on ? "playing" : "quiet"); } };
  for (const n of ["play", "playing", "pause", "ended", "emptied"]) addEventListener(n, () => setTimeout(listen, n === "play" || n === "playing" ? 0 : 1800), true);  // a short gap between two songs is not the end
  whole = on => tell(on ? "whole" : "part"); tell("hello");
}
