// Apps open here, inside the page. VoidCloud logs you in to them (see server/gate.py), so there is nothing to type.
import { session, api, el, button, note, wait, appUrl } from "/ui.js";
import { icon, appIcon } from "/icons.js";
const $ = id => document.getElementById(id), open = new Map();  // name -> { frame, info, playing }
let shown = ""; const WHOLE = new Set(["books"]);
const look = () => ({ theme: localStorage.theme || "dark", accent: localStorage.accent || "amber" }), origin = a => `http://${location.hostname}:${a.info.port}`;
const say = (a, message) => a.frame.contentWindow?.postMessage({ voidcloud: message }, origin(a));
function close(name) { const a = open.get(name); if (a) { a.frame.remove(); open.delete(name); } running(); }

// What plays on while you are somewhere else, such as the radio.
function running() {
  const some = [...open].filter(([n, a]) => a.playing && n !== shown); $("running").hidden = !some.length;
  $("running").replaceChildren(...some.map(([n, a]) => { const stop = el("button", { type: "button", className: "ib", ariaLabel: `Stop ${a.info.title}`, title: `Stop ${a.info.title}`, onclick: () => close(n) }, icon("close")); return el("div", {}, el("a", { href: `#/apps/${n}/open` }, appIcon(a.info), el("span", { textContent: `${a.info.title} is playing` })), stop); }));
}
// Called whenever another page opens. An app that plays something stays, the others end, so the box can let them sleep.
export function leave(next) {
  shown = next; document.body.classList.toggle("inapp", !!next); document.body.classList.remove("whole"); $("frames").hidden = !next; $("waking")?.remove();
  for (const [n, a] of [...open]) { a.frame.hidden = n !== next; if (n === next) { a.left = 0; say(a, { away: false }); } else { a.left ||= Date.now(); say(a, { away: true }); } }
  // The two you used last stay ready, so going back and forth is instant. Live pictures of cameras would go on, so those end.
  const idle = [...open].filter(([n, a]) => n !== next && !a.playing).sort((a, b) => b[1].left - a[1].left); for (const [n, a] of idle.filter(([, a], i) => i > 1 || a.info.library === "cameras" || innerWidth <= 720 && i > 0)) close(n);
  running();
}
// An app that sleeps begins to wake up as soon as you point at it.
const poked = new Map(); let dwell;
for (const kind of ["pointerover", "focusin", "touchstart"]) addEventListener(kind, e => { const name = e.target.closest?.("a[href]")?.getAttribute("href")?.match(/^#\/apps\/([a-z][a-z0-9-]*)\/open$/)?.[1]; clearTimeout(dwell); if (!name || open.has(name) || Date.now() - (poked.get(name) || 0) < 60000) return; dwell = setTimeout(() => { poked.set(name, Date.now()); api("POST", `/apps/${name}/wake`).catch(() => {}); }, kind === "pointerover" ? 90 : 0); }, { passive: true });
addEventListener("loggedout", () => { for (const n of [...open.keys()]) close(n); leave(""); });
addEventListener("look", () => { for (const a of open.values()) say(a, { look: look() }); });
addEventListener("message", e => {
  const hit = [...open].find(([, a]) => a.frame.contentWindow === e.source); if (!hit || e.origin !== origin(hit[1]) || !e.data || typeof e.data !== "object") return;
  const [name, a] = hit, what = e.data.voidcloud;
  if (what === "hello") say(a, { look: look() });
  // Only an app whose code comes with VoidCloud. Another one could draw a false login over the whole screen.
  else if (what === "whole" || what === "part") { if (name === shown && WHOLE.has(a.info.library)) document.body.classList.toggle("whole", what === "whole"); }
  else if (what === "playing" || what === "quiet") { a.playing = what === "playing"; running(); }
  else if (what === "login" && Date.now() - a.entered > 15000) enter(name).catch(err => note(err.message, true));  // its pass has run out
});

async function enter(name) {
  if (location.protocol === "https:") throw Error("apps don't open from outside yet, only VoidCloud itself does. They work at home, or through the VPN app");
  const info = await api("POST", `/apps/${name}/enter`); let a = open.get(name);
  if (["stopped", "failed", "off"].includes(info.state)) { close(name); return info; }
  if (shown !== name) return info;
  if (!a) {
    // The app gets a page of its own in here. It can't touch the page around it, or move it somewhere else.
    const frame = el("iframe", { title: info.title }); frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-downloads allow-modals allow-popups allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation"); frame.allow = "fullscreen; autoplay; clipboard-write"; a = { frame, playing: false }; open.set(name, a);
  }
  a.info = info; a.entered = Date.now(); document.body.classList.remove("whole"); const asleep = info.state !== "running", cover = el("div", { id: "waking" }, el("p", { textContent: asleep ? `Waking up ${info.title}` : `Opening ${info.title}` }), el("span", { className: "meter moving" }, el("i"))); $("waking")?.remove(); $("frames").append(cover);
  a.frame.onload = () => cover.remove(); a.frame.src = `http://${location.hostname}:${info.port}${info.path}`; if (!a.frame.isConnected) $("frames").append(a.frame); return info;
}

export async function openApp(view, ctx, name) {
  const plain = () => { document.body.classList.remove("inapp"); $("frames").hidden = true; }; let info;
  try { info = open.get(name)?.info || await enter(name); } catch (e) {
    if (!ctx.alive()) return; plain();
    return view.append(el("div", { className: "appbar" }, el("a", { href: "#/apps", className: "crumb" }, icon("back"), "Apps")), el("section", { className: "panel gap" }, el("h2", { textContent: "This app can't be opened" }), el("p", { className: "dim", textContent: e.message[0].toUpperCase() + e.message.slice(1) + "." })));
  }
  if (!ctx.alive()) return; const extra = name.startsWith("+"); document.title = `${info.title} - VoidCloud`;
  const bar = (...more) => el("div", { className: "appbar" }, el("a", { href: "#/apps", className: "crumb" }, icon("back"), "Apps"), el("span", { className: "dim", textContent: "/" }), el("span", { className: "grow", textContent: info.title }), ...more);
  const settings = session.admin && el("a", { className: "button", href: extra ? "#/apps/+extra/" + name.slice(1) : "#/apps/" + name, textContent: "Settings" });
  if (!open.has(name) || info.doing) {
    plain(); if (info.doing) { close(name); ctx.every(3000, async () => { if (!(await api("GET", "/launcher")).apps.some(a => a.name === name)) return; dispatchEvent(new Event("hashchange")); }); return view.append(bar(settings), el("section", { className: "panel gap" }, el("h2", { textContent: `${info.title} is getting ready` }), el("p", { className: "dim", textContent: info.doing + ". This can take some minutes the first time. It opens by itself when it is ready." }), el("span", { className: "meter moving" }, el("i")))); } const go = button("Turn it on", async step => { await api("POST", `/apps/${name}/start`); for (let i = 0; i < 60; i++) { const a = await api("GET", "/apps/" + name); if (a.web) break; if (a.state === "failed") { location.hash = "#/apps/" + name; return; } await wait(400); } if (ctx.alive()) dispatchEvent(new Event("hashchange")); }, "main", "Turning on " + info.title);
    return view.append(bar(settings), el("section", { className: "panel gap" }, el("h2", { textContent: info.state === "failed" ? `${info.title} has a problem` : `${info.title} is turned off` }), el("p", { className: "dim", textContent: session.admin ? info.state === "failed" ? "Its settings page says what went wrong." : "Turn it on to use it." : "Ask whoever manages this box to turn it on." }), session.admin && info.state !== "failed" && !extra && go));
  }
  view.append(bar(button("Reload", () => enter(name)), el("a", { className: "button wide", href: appUrl(info) + (info.home || "/").slice(1), target: "_blank", rel: "noreferrer", textContent: "Own tab" }), settings));
}
