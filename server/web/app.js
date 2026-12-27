// The shell: login, menu, and switching pages. Pages come from the modules installed on the box.
import { session, api, act, note, el, head, empty, popup, button, report, fromHash } from "/ui.js";
import { icon } from "/icons.js";
import { palette } from "/palette.js";
import { leave } from "/frames.js";
import { stale } from "/news.js";
const $ = id => document.getElementById(id), view = $("view");
let modules = [], current = 0, setup = false;

if (location.hash.startsWith("#token=")) { session.token = localStorage.token = decodeURIComponent(location.hash.slice(7)); history.replaceState(null, "", "/"); }

// mode: "login", "setup" (make the first account) or "wait" (nobody has opened it with the box's key yet)
function door(mode) {
  current++; modules = []; view.replaceChildren(); setup = mode === "setup"; $("shell").hidden = true; $("login").hidden = false; $("fields").hidden = mode === "wait"; $("logintext").hidden = mode === "login"; document.title = "VoidCloud";
  $("logintext").textContent = setup ? "Create your account. You will be the admin." : "VoidCloud has no accounts yet. Open the link that the installer showed to create the first one. On the computer itself, sudo voidcloud link shows it again.";
  $("second").hidden = true; $("code").value = ""; $("enter").textContent = setup ? "Create account" : "Log in"; $("password").autocomplete = setup ? "new-password" : "current-password"; $("password").minLength = setup ? 8 : 0; if (mode !== "wait") $("name").focus();
}
const forget = () => { session.token = ""; localStorage.removeItem("token"); };
session.onLogout = () => { if (session.token) { dispatchEvent(new Event("loggedout")); forget(); door("login"); } };
$("logout").onclick = act($("logout"), async () => { try { await api("POST", "/logout"); } finally { session.onLogout(); } });
$("keys").textContent = /Mac|iP/.test(navigator.platform) ? "⌘K" : "Ctrl K"; $("find").prepend(icon("search")); $("find").ariaLabel = "Search"; $("find").onclick = () => palette(modules);
addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && modules.length) { e.preventDefault(); palette(modules); } });
$("login").onsubmit = act($("enter"), async () => {
  const body = JSON.stringify({ name: $("name").value.trim().toLowerCase(), password: $("password").value, code: $("code").value });
  const { token, code } = await api("POST", setup ? "/setup" : "/login", body); if (code) { $("second").hidden = false; $("code").focus(); return; } session.token = localStorage.token = token; $("password").value = $("code").value = ""; $("second").hidden = $("note").hidden = true; await start();
});

// On a phone the first four pages stay at the bottom of the screen, and the rest is behind More.
const main = () => modules.filter(m => !m.group).slice(0, 4), GROUPS = { "": "", box: "Manage the box", you: "You" };
const entry = m => { const a = el("a", { href: "#/" + m.id }, icon(m.id), m.title); a.dataset.id = m.id; return a; };
function drawMenu() {
  const more = el("button", { type: "button", id: "more" }, icon("more"), "More"); more.dataset.id = "+more";
  more.onclick = () => { const list = el("div", { className: "morelist" }, ...modules.filter(m => !main().includes(m)).map(entry), el("button", { type: "button", className: "link", textContent: "Log out", onclick: () => { close(); $("logout").click(); } })), close = popup("More", list); for (const a of list.querySelectorAll("a")) a.onclick = () => close(); };
  $("menu").replaceChildren(...Object.keys(GROUPS).flatMap(g => { const some = modules.filter(m => m.group === g); return some.length ? [GROUPS[g] && el("small", { textContent: GROUPS[g] }), ...some.map(m => { const a = entry(m); if (!main().includes(m)) a.classList.add("rest"); return a; })].filter(Boolean) : []; }), more);
}
// The page you leave stays until the new one has something to show, so nothing flashes or jumps.
function reveal(box) {
  const old = [...view.children]; if (!old.length || !view.offsetHeight) return view.replaceChildren(box);
  const done = () => { watch.disconnect(); clearTimeout(late); for (const o of old) o.remove(); box.classList.remove("coming"); }, watch = new MutationObserver(done), late = setTimeout(done, 350);
  for (const o of old) { if (o.classList.contains("coming")) o.remove(); else o.inert = true; } box.classList.add("coming"); view.append(box); watch.observe(box, { childList: true });
}
addEventListener("boxback", () => stale()); addEventListener("visibilitychange", () => stale()); setInterval(stale, 60000);
let stuck = false; addEventListener("boxback", () => { if (modules.length) stuck && show(); else first().catch(() => {}); });
async function show() {
  stuck = false;
  const [id, ...rest] = location.hash.slice(2).split("/").map(fromHash), mod = modules.find(m => m.id === id) || modules[0], mine = ++current, box = el("div", { className: "page" }); box.dataset.at = mod.id; leave(mod.id === "apps" && rest.at(-1) === "open" ? rest[0] : "");
  document.title = `${mod.title} - VoidCloud`;
  for (const a of $("menu").querySelectorAll("a, button")) a.dataset.id === mod.id || (a.dataset.id === "+more" && !main().includes(mod)) ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  const ctx = {
    path: mod.id === id ? rest.join("/") : "", title: mod.title,
    alive: () => mine === current,
    // Repeat while this page is open and visible. Never overlaps itself, and stops when you leave.
    every(ms, fn) { let failed = false; const run = async () => { if (!ctx.alive()) return; if (!document.hidden) try { await fn(); failed = false; } catch (e) { if (ctx.alive() && !failed && !e.lost) note(e.message, true); failed = true; } setTimeout(run, ms); }; setTimeout(run, ms); },
  };
  // Listen to a window event while this page is open.
  ctx.on = (name, fn) => { const f = e => ctx.alive() ? fn(e) : removeEventListener(name, f); addEventListener(name, f); };
  const loading = el("span", { id: "loading", className: "meter moving" }, el("i")), late = setTimeout(() => document.body.append(loading), 300);
  try { const page = await import(`/pages/${mod.id}.js`); if (!ctx.alive()) return; reveal(box); await page.default(box, ctx); }
  catch (e) { report("Page " + mod.title, e); if (ctx.alive()) { stuck = true; box.replaceChildren(head(mod.title), el("section", { className: "panel gap" }, el("h2", { textContent: "This page could not open" }), el("p", { className: "dim", textContent: e.lost || /import|module/i.test(e.message) ? "The box didn't answer. It opens by itself once the box is back." : e.message }), el("div", { className: "row" }, button("Try again", show, "main")))); view.replaceChildren(box); } }
  finally { clearTimeout(late); loading.remove(); }
}
async function start() {
  const menu = await api("GET", "/modules"); if (menu.setup) return door("setup");
  modules = menu.modules; session.user = menu.user; session.admin = menu.admin; session.key = menu.key; $("who").textContent = menu.user;
  drawMenu();
  $("login").hidden = true; $("shell").hidden = false; await show();
  setTimeout(() => { for (const m of modules) import(`/pages/${m.id}.js`).catch(() => {}); }, 600);  // so other pages open at once
  if (menu.broken.length) note("Could not load: " + menu.broken.join(", "), true);
}
addEventListener("hashchange", () => { dispatchEvent(new Event("leaving")); for (const d of document.querySelectorAll("dialog.popup[open]")) d.close(); if (session.token && modules.length) { show(); view.focus({ preventScroll: true }); scrollTo(0, 0); } });
const first = async () => session.token ? start() : (h => door(h.open ? "setup" : h.setup ? "wait" : "login"))(await api("GET", "/health"));
first().catch(e => { if (e.lost) { $("login").hidden = true; return; } if (session.token) { door("login"); note(e.message, true); } else if ($("login").hidden) { door("login"); note(e.message, true); } });
