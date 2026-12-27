import { session, tile, toggle, appUrl, api, q, el, bytes, section, state, button, ask, act, work, wait, note, upload, output, popup, copyText, empty, live, detail, appLink, stat, chart, head, brief } from "/ui.js";
import { icon, appIcon, fileIcon, LOOKS } from "/icons.js";
import { menu, dots } from "/menu.js";
import { extra } from "/extras.js";
import { openApp } from "/frames.js";
const START = {
  "Simple script": ["main.py", 'import os\n\nprint("Hello from VoidCloud")\n\n# Files saved in DATA_DIR are kept when you update the app.\nprint("My data folder:", os.environ["DATA_DIR"])\n'],
  "Web page": ["main.py", 'import os\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n\nclass Page(BaseHTTPRequestHandler):\n    def do_GET(self):\n        body = "<h1>Hello from my own page</h1>".encode()\n        self.send_response(200)\n        self.send_header("Content-Type", "text/html; charset=utf-8")\n        self.send_header("Content-Length", str(len(body)))\n        self.end_headers()\n        self.wfile.write(body)\n\nprint("Ready. Press Open to see the page.")\nHTTPServer(("0.0.0.0", int(os.environ["PORT"])), Page).serve_forever()\n'],
  "Repeat every few minutes": ["main.py", 'import time\n\nMINUTES = 10\n\ndef job():\n    print(time.strftime("%H:%M"), "Doing the job")\n\nwhile True:\n    try:\n        job()\n    except Exception as e:\n        print("That went wrong:", e)\n    time.sleep(MINUTES * 60)\n'],
  "Shell script": ["main.sh", 'echo "Hello from the shell"\ndate\nuptime\n'],
};
const isOn = a => ["running", "starting", "asleep"].includes(a.state), titled = a => a.title || a.name;
const openLink = (a, kind = "") => el("a", { className: "button " + kind, href: appLink(a), textContent: "Open" });
const go = to => { location.hash = "#/apps" + (to ? "/" + to : ""); }, back = (to = "", text = "All apps") => el("p", {}, el("a", { className: "goback", href: "#/apps" + to, textContent: text }));
// The short name used in addresses, made from whatever someone typed.
const short = t => t.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^[^a-z]+|-+$/g, "").slice(0, 32).replace(/-+$/, "") || "app";
const PROBLEM = "It stopped because of a problem.";

// Waits until an app that was just started works: its page answers, it finished, or it stopped with a problem.
async function settle(name, step) {
  step?.(null, "Waiting until it is ready"); let a; const start = Date.now();
  do { await wait(350); a = await api("GET", "/apps/" + name); step?.(null, a.doing ? a.doing + ". This can take some minutes the first time" : "Waiting until it is ready"); } while (!a.why && Date.now() - start < (a.doing ? 1500000 : a.state === "starting" ? 40000 : a.state === "running" && !a.web ? 5000 : 0)); return a;
}
const say = a => { if (a.state === "failed" || a.why) note(`${titled(a)} has a problem. ${a.why || PROBLEM}`, true); else note(a.state === "stopped" ? `${titled(a)} ran and finished` : `${titled(a)} is ${a.web ? "ready" : "on"}`); };
// The happy ending of installing or creating something.
function ready(a) {
  if (a.state === "failed" || a.why) return go(a.name);  // its page says what went wrong
  if (!a.web) { say(a); return go(a.name); } note(`${titled(a)} is ready`); location.hash = appLink(a);
}
async function send(name, blob, file, step, more = {}) { const r = await upload(`/apps/${name}` + q({ ...(file ? { file } : {}), ...more }), blob, n => n < blob.size ? step(n / blob.size, "Uploading") : step(null, "Unpacking and starting")); return settle(r.name, step); }

// Inputs for an app's settings. read() gives { values, clear }.
function fields(list) {
  const rows = list.map(f => {
    const i = el("input", { type: f.type, value: f.value ?? f.default, required: f.required && !f.set, placeholder: f.set ? "Set. Leave empty to keep it" : "", autocomplete: f.type === "password" ? "new-password" : "off", maxLength: 2000 }), off = el("input", { type: "checkbox" });
    return { f, i, off, node: el("div", { className: "field" }, el("label", { className: "field" }, f.label, i), f.help && el("span", { className: "dim small", textContent: f.help }), f.set && !f.required && el("label", { className: "check small" }, off, "Remove it")) };
  });
  return { nodes: rows.map(r => r.node), read: () => ({ values: Object.fromEntries(rows.map(r => [r.f.key, r.i.value])), clear: rows.filter(r => r.off.checked).map(r => r.f.key) }) };
}

const drafts = new Map(); addEventListener("beforeunload", e => { if (drafts.size) e.preventDefault(); }); addEventListener("loggedout", () => drafts.clear());  // code you changed but didn't save yet

export default async function (view, ctx) {
  const at = ctx.path; if (at.endsWith("/open")) return openApp(view, ctx, at.slice(0, -5)); if (!session.admin) return mine(view, ctx); if (at.startsWith("+library/")) return shelfOne(view, at.slice(9)); if (at === "+library") return library(view); if (at.startsWith("+extra/")) return extra(view, ctx, at.slice(7)); if (at === "+new") return editor(view); if (at === "+upload") return uploader(view); if (at === "+fetch") return fetcher(view); if (at.startsWith("+edit/")) { location.replace("#/apps/" + at.slice(6) + "/code"); return; } if (at) return one(view, ctx, ...at.split("/")); return all(view, ctx);
}

// --- what can be done with an app: the same menu on the list and on its own page ---
async function turn(a, what, after, step) {
  const run = async step => { await api("POST", `/apps/${a.name}/${what}`); if (what === "stop") note(`${titled(a)} is off. Its data is kept.`); else say(await settle(a.name, step)); };
  await (step ? run(step) : work(`${{ stop: "Turning off", start: "Turning on", restart: "Restarting" }[what]} ${titled(a)}`, run)); await after();
}
const update = (a, after) => work("Updating " + titled(a), async step => { await api("POST", `/library/${a.library}/install`, JSON.stringify({ name: a.name })); say(await settle(a.name, step)); }).then(after);
const rename = async (a, after) => { const t = await ask("New name", "Rename", titled(a)); if (t) { await api("POST", `/apps/${a.name}/title`, JSON.stringify({ title: t })); await after(); } };
const drop = async a => { if (await ask(`Delete ${titled(a)} and everything it saved? This can't be undone.`, "Delete app")) { await work("Deleting " + titled(a), () => api("DELETE", "/apps/" + a.name)); note(`Deleted ${titled(a)}`); return true; } };
function dress(a, after) {
  const pick = { icon: a.look?.icon || "", color: a.look?.color || 0 }, show = el("div", { className: "row" }), icons = el("div", { className: "iconpick", role: "group", ariaLabel: "Picture" }), colors = el("div", { className: "row tight", role: "group", ariaLabel: "Colour" });
  const draw = () => {
    show.replaceChildren(appIcon({ ...a, look: pick }), el("strong", { textContent: titled(a) }));
    const one = (kid, on, label, fn, cls = "") => { const b = el("button", { type: "button", className: cls, title: label, ariaLabel: label, onclick: () => { fn(); draw(); } }, kid || ""); b.setAttribute("aria-pressed", on); return b; };
    icons.replaceChildren(one(a.library ? icon(a.library) : "Aa", !pick.icon, "The normal one", () => pick.icon = "", "ib"), ...LOOKS.map(n => one(icon(n), pick.icon === n, n, () => pick.icon = n, "ib"))); colors.replaceChildren(...[1, 2, 3, 4, 5, 6, 7, 8].map(c => one("", pick.color === c, "Colour " + c, () => pick.color = pick.color === c ? 0 : c, "dye hue" + c)));
  }; draw();
  const close = popup("Picture and colour", el("div", { className: "gap" }, show, icons, colors, el("div", { className: "row end" }, button("Save", async () => { await api("POST", `/apps/${a.name}/look`, JSON.stringify(pick)); close(); await after(); }, "main")))); close.box.classList.add("small-popup");
}
function actions(a, after, gone) {
  const on = isOn(a), path = "/apps/" + a.name;
  return [a.web && { text: "Open", icon: "go", href: appLink(a) }, a.web && { text: "Open in its own tab", icon: "outside", href: appUrl(a), outside: true }, a.web && { text: "Copy its address", icon: "link", run: () => copyText(appUrl(a)) }, null,
    a.update && { text: "Update", icon: "up", run: () => update(a, after) }, !on && { text: "Turn on", icon: "power", run: () => turn(a, "start", after) }, on && { text: "Restart", icon: "again", run: () => turn(a, "restart", after) }, a.state === "running" && a.sleeps && { text: "Sleep now", icon: "moon", run: async () => { await api("POST", path + "/sleep", JSON.stringify({ now: true })); await after(); } }, on && { text: "Turn off", icon: "power", run: () => turn(a, "stop", after) }, null,
    { text: "Settings", icon: "system", href: `#/apps/${a.name}/settings` }, !a.library && { text: "Code", icon: "code", href: `#/apps/${a.name}/code` }, { text: "Messages", icon: "rows", href: `#/apps/${a.name}/messages` }, { text: "Rename", icon: "edit", run: () => rename(a, after) }, { text: "Picture and colour", icon: "photo", run: () => dress(a, after) }, null, { text: "Delete", icon: "trash", danger: true, run: async () => { if (await drop(a)) await gone(); } }];
}

// --- all your apps ---
async function all(view, ctx) {
  const list = el("div", { className: "appcards" }), use = el("div", { className: "memory" }), chips = el("div", { className: "chips" }), fresh = el("div"), old = el("div"), seen = {}, search = el("input", { type: "search", placeholder: "Search your apps", ariaLabel: "Search your apps", hidden: true }); fresh.hidden = true; let show = "all", updating = false;
  view.append(head("Apps", search, el("a", { className: "button main", href: "#/apps/+library", textContent: "Add an app" })), fresh, old, use, section("", chips, list)); search.oninput = () => draw(); search.onkeydown = e => { if (e.key === "Enter") list.querySelector("a.appmain")?.click(); };
  // One after the other, because the box is slow. One that fails doesn't stop the rest.
  const updateAll = async todo => {
    updating = true; fresh.hidden = true; const bad = [];
    try { await work("Updating your apps", async step => { for (const [i, a] of todo.entries()) { step(i / todo.length, `${titled(a)}, ${i + 1} of ${todo.length}`); try { await api("POST", `/library/${a.library}/install`, JSON.stringify({ name: a.name })); await settle(a.name, () => {}); } catch { bad.push(titled(a)); } } }); } finally { updating = false; }
    note(bad.length ? `Not updated: ${bad.join(", ")}` : "All apps are up to date", bad.length > 0); await apps();
  };
  const KINDS = { all: ["All", () => true], on: ["On", a => a.state === "running" || a.state === "starting"], asleep: ["Asleep", a => a.state === "asleep"], off: ["Off", a => a.state === "stopped" || a.state === "off"], bad: ["Has a problem", a => a.state === "failed" || a.why] };
  function draw() {
    if (!seen.apps || !seen.extras) return; const own = seen.apps.apps, big = seen.extras.extras.filter(x => x.state !== "off" || x.error).map(x => { const web = x.id === "torrents" && x.state === "running"; return { ...x, big: true, web, name: "+" + x.id }; }), every = [...big, ...own], todo = own.filter(a => a.update);
    fresh.hidden = updating || todo.length < 2; fresh.replaceChildren(el("div", { className: "alert row" }, el("span", { className: "grow", textContent: `${todo.length} apps have a new version. Your data and settings are kept.` }), button("Update all", () => updateAll(todo), "main")));
    const gone = own.filter(a => a.retired); old.replaceChildren(...(gone.length && !localStorage.keepold ? [el("div", { className: "alert row" }, el("span", { className: "grow", textContent: `${gone.map(titled).join(", ").replace(/, ([^,]*)$/, " and $1")} ${gone.length > 1 ? "are" : "is"} no longer in the store. ${gone.length > 1 ? "They" : "It"} still work${gone.length > 1 ? "" : "s"}, but there are better apps now.` }), button("Keep", () => { localStorage.keepold = 1; draw(); }), button(gone.length > 1 ? "Delete them" : "Delete it", async () => {
      if (!await ask(`Delete ${gone.map(titled).join(", ")} and everything ${gone.length > 1 ? "they" : "it"} saved? This can't be undone.`, "Delete")) return; await work("Deleting", async step => { for (const [i, a] of gone.entries()) { step(i / gone.length, titled(a)); await api("DELETE", "/apps/" + a.name); } }); await apps(); }, "danger"))] : []));
    // The memory of the box, and who uses it.
    const box = seen.apps.box, up = own.filter(a => a.memory > 0).sort((a, b) => b.memory - a.memory), total = box.total * 1e6, mine = up.reduce((n, a) => n + a.memory, 0), rest = Math.max(0, total - box.available * 1e6 - mine), zzz = own.filter(a => a.state === "asleep").length, part = (cls, size, title) => { const i = el("i", { className: cls, title }); i.style.width = size / total * 100 + "%"; return i; };
    use.hidden = !own.length; use.replaceChildren(el("div", { className: "row" }, el("span", { className: "grow small" }, el("strong", { textContent: `${box.available} MB of memory free` }), el("span", { className: "dim", textContent: ` of ${box.total} MB` })), el("span", { className: "dim small", textContent: `Apps use ${bytes(mine)}${zzz ? `. ${zzz} asleep, using nothing` : ""}` })), el("div", { className: "stack100", role: "img", ariaLabel: `Memory: ${bytes(rest)} for the system, ${up.map(a => `${bytes(a.memory)} for ${titled(a)}`).join(", ")}` }, part("k-other", rest, "The system: " + bytes(rest)), ...up.map(a => { const s = appIcon(a).className.replace("appicon ", ""); return part("dyed " + s, a.memory, `${titled(a)}: ${bytes(a.memory)}`); })));
    search.hidden = every.length < 6; const n = Object.fromEntries(Object.entries(KINDS).map(([k, [, f]]) => [k, every.filter(f).length])); if (!n[show]) show = "all"; chips.hidden = every.length < 4 || Object.keys(KINDS).filter(k => n[k] && n[k] < every.length).length === 0;
    chips.replaceChildren(...Object.entries(KINDS).filter(([k]) => n[k]).map(([k, [t]]) => { const b = el("button", { type: "button", className: "chip", textContent: `${t} ${n[k]}`, onclick: () => { show = k; draw(); } }); b.setAttribute("aria-pressed", show === k); return b; }));
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean), some = every.filter(a => KINDS[show][1](a) && words.every(w => `${titled(a)} ${a.about}`.toLowerCase().includes(w))); list.replaceChildren(...some.map(card), ...(every.length ? some.length ? [] : [empty("None of your apps fits that.")] : [el("div", { className: "nofiles" }, icon("apps"), el("strong", { textContent: "No apps yet" }), el("p", { className: "dim", textContent: "Add your first one. It takes one press." }), el("a", { className: "button main", href: "#/apps/+library", textContent: "Choose your first app" }))]));
  }
  function card(a) {
    const bad = a.state === "failed" || a.why || (a.big && a.error), home = a.big ? "#/apps/+extra/" + a.id : "#/apps/" + a.name, items = () => a.big ? [a.web && { text: "Open", icon: "go", href: appLink(a) }, { text: "Settings", icon: "system", href: home }] : actions(a, apps, apps);
    const under = [a.doing, !a.doing && a.memory > 0 && bytes(a.memory), a.update && "new version"].filter(Boolean).join(", "), quick = bad ? el("a", { className: "button", href: home, textContent: "Fix it" }) : a.update ? button("Update", () => update(a, apps)) : !isOn(a) && !a.big ? button("Turn on", step => turn(a, "start", apps, step), "", "Turning on " + titled(a)) : null;
    const c = el("div", { className: "appcard" }, el("a", { className: "appmain", href: a.web ? appLink(a) : home, title: a.about || "" }, appIcon(a), el("span", { className: "fmain" }, el("strong", { textContent: titled(a) }), el("span", { className: "small under" }, el("i", { className: "lamp " + (bad ? "off" : a.state === "running" ? "on" : a.state === "asleep" ? "zzz" : "") }), state(bad ? "failed" : a.state), under && el("span", { className: "dim", textContent: under })))), quick, dots("Actions for " + titled(a), items)); c.classList.toggle("isoff", !isOn(a) && !bad && !a.big);
    c.oncontextmenu = e => { e.preventDefault(); menu(e, items()); }; return c;
  }
  const gotApps = d => { seen.apps = d; draw(); }, gotExtras = d => { seen.extras = d; draw(); }, apps = () => live("/apps", gotApps);
  ctx.every(5000, () => Promise.all([apps(), live("/extras", gotExtras)])); await Promise.all([apps(), live("/extras", gotExtras)]);
}

// For people who don't manage the box: just the apps they may open.
async function mine(view, ctx) {
  const list = el("div", { className: "launch" }); view.append(head("Apps"), section("", list));
  const draw = r => list.replaceChildren(...(r.apps.length ? r.apps.map(a => tile(appIcon(a), titled(a), appLink(a))) : [empty("There are no apps for you yet. Ask whoever manages this box.")])); ctx.every(10000, () => live("/launcher", draw)); await live("/launcher", draw);
}

// Lets you choose a folder inside Shared. Gives its path, or nothing.
const pickFolder = start => new Promise(ok => {
  let at = start ? start.split("/").slice(0, -1).join("/") : "shared", picked = ""; const list = el("div", { className: "pick" }), here = el("p", { className: "dim small" }), choose = button("Choose this folder", () => { picked = at; close(); }, "main");
  const show = async p => { const r = await api("GET", "/files" + q({ path: p })); at = p; here.textContent = p.replace(/^shared/, "Shared").split("/").join(" / "); choose.disabled = p === "shared"; const subs = r.entries.filter(f => f.folder && !(p === "shared" && f.name.startsWith("USB-"))); list.replaceChildren(...(p !== "shared" ? [el("div", { className: "item" }, button("Up one folder", () => show(p.split("/").slice(0, -1).join("/")), "link"))] : []), ...subs.map(f => el("div", { className: "item" }, button(f.name, () => show(p + "/" + f.name), "link"))), ...(subs.length || p !== "shared" ? [] : [empty("There are no folders in Shared yet. Make one on the Files page.")])); };
  const close = popup("Choose a folder", el("div", { className: "gap" }, here, list, el("div", { className: "row end" }, choose)), [], () => ok(picked)); close.box.classList.add("small-popup"); show(at).catch(() => show("shared").catch(e => note(e.message, true)));
});

// --- one app, with a tab for each kind of thing ---
async function one(view, ctx, name, tab = "") {
  const path = "/apps/" + name; let a = await api("GET", path); const own = !a.library, top = el("div"), body = el("div", { className: "tabbody" }), TABS = { "": "Overview", settings: "Settings", ...(own ? { code: "Code" } : {}), messages: "Messages", more: "More" }; if (!TABS[tab]) tab = "";
  const tabs = el("nav", { className: "tabs", ariaLabel: "Parts of this page" }, ...Object.entries(TABS).map(([id, t]) => { const l = el("a", { href: `#/apps/${name}${id && "/" + id}`, textContent: t }); if (id === tab) l.setAttribute("aria-current", "page"); return l; }));
  const load = async () => { const b = await api("GET", path), changed = JSON.stringify(b) !== JSON.stringify(a); a = b; if (changed && ctx.alive()) draw(); }, redo = async () => { await load(); await fill(); };
  const undo = async () => { await work("Going back", async step => { await api("POST", path + "/undo"); say(await settle(name, step)); }); await redo(); };
  // Python packages, with the tool that gets them if this box doesn't have it yet.
  const get = async (list, step) => { if (list.length && !(await api("GET", "/tools")).tools.find(t => t.id === "pip").ready) await getTool("pip", "the tool for packages", step); await api("POST", path + "/packages", JSON.stringify({ packages: list })); say(await settle(name, step)); await redo(); };
  const choose = async () => { const s = await ask("Python packages, separated by spaces, such as: flask requests", "Save and restart", a.packages.join(" "), "text", true); if (s !== false) await work("Getting packages", step => get(s.split(/[\s,]+/).filter(Boolean), step)); };
  function draw() {
    const on = isOn(a), bad = a.state === "failed" || a.why, link = (text, to, main) => el("a", { className: "button" + (main ? " main" : ""), href: `#/apps/${name}/${to}`, textContent: text });
    top.replaceChildren(back(), el("div", { className: "apphead" }, appIcon(a), el("div", { className: "grow" }, el("h1", { textContent: titled(a) }), el("p", { className: "statusline wrap" }, el("i", { className: "lamp " + (bad ? "off" : a.state === "running" ? "on" : "") }), state(bad ? "failed" : a.state), a.doing && el("span", { className: "small", textContent: a.doing }), own && a.kind && el("span", { className: "dim small", textContent: a.kind }))), a.web ? openLink(a, "main") : !on && !bad && button("Turn on", step => turn(a, "start", redo, step), "main", "Turning on " + titled(a)), dots("Actions for " + titled(a), () => actions(a, redo, () => go("")))),
      ...(bad ? [el("div", { className: "alert serious gap" }, el("strong", { textContent: "What went wrong" }), el("p", { textContent: a.why || PROBLEM }), el("div", { className: "row" }, ...[a.package && button("Get " + a.package, step => get([...a.packages, a.package], step), "main", "Getting " + a.package), a.fix === "packages" && button("Change the packages", choose, "main"), own && (a.fix === "code" || a.fix === "package") && link("Edit the code", "code", !a.package), (["node", "pip", "kiwix"].includes(a.fix)) && button({ node: "Install Node.js", pip: "Get the packages", kiwix: "Get Kiwix" }[a.fix], async step => { await getTool(a.fix, { node: "Node.js", pip: "the tool for packages", kiwix: "Kiwix" }[a.fix], step); await api("POST", path + "/restart"); say(await settle(name, step)); await redo(); }, "main", "Installing"), a.previous && button("Go back to the version before", undo), a.fix === "settings" && link("Go to settings", "settings", true), button("Try again", step => turn(a, "restart", redo, step), a.fix ? "" : "main", "Starting " + titled(a)), tab !== "messages" && link("Read its messages", "messages")].filter(Boolean)))] : []),
      ...(a.update ? [el("div", { className: "alert row" }, el("span", { className: "grow", textContent: "A new version is ready. Your data and settings are kept." }), button("Update", () => update(a, redo), "main"))] : []));
  }
  const line = (t, d, b) => el("div", { className: "item" }, el("div", { className: "name" }, t, el("div", { className: "dim small", textContent: d })), b);
  const parts = {
    "": async () => {
      const mem = chart("Memory", bytes, null), stats = el("div", { className: "stats" }), who = Array.isArray(a.who) ? `${a.who.length} people` : { people: "Everyone here", admins: "Only admins", public: "No login" }[a.who];
      body.replaceChildren(...[a.about && el("p", { className: "dim", textContent: a.about }), stats, a.web && el("div", { className: "panel row" }, el("span", { className: "grow" }, el("span", { className: "dim small", textContent: "Its own address" }), el("div", {}, el("code", { className: "big", textContent: appUrl(a) }))), button("Copy address", () => copyText(appUrl(a)))),
        own && a.state === "running" && !a.web && !a.doing && el("p", { className: "dim small", textContent: "It is on, but has no page. If it should have one, let it listen on the port in PORT." }), mem].filter(Boolean));
      const look = async () => { const u = await api("GET", path + "/usage"); if (!ctx.alive()) return; stats.replaceChildren(stat("Memory", u.memory ? bytes(u.memory) : "None", a.state === "asleep" ? "asleep" : a.state === "running" ? "in use now" : "it is off"), stat("Space on the drive", (u.whole ? "" : "over ") + bytes(u.code + u.data), `${bytes(u.data)} is what it saved`), stat("Who can open it", who, "see Settings"), stat("When nobody uses it", a.sleeps ? "It sleeps" : "Stays on", a.sleeps ? "and wakes when opened" : "see Settings")); mem.hidden = u.past.length < 3; mem.set(u.past); }; mem.hidden = true; await look(); ctx.every(30000, look);
    },
    settings: async () => {
      const s = await api("GET", path + "/settings"), f = fields(s.fields), extra = el("textarea", { className: "short", ariaLabel: "Your own variables", placeholder: "NAME=value", spellcheck: false, value: Object.entries(s.extra).map(e => e.join("=")).join("\n") }), ok = el("button", { className: "main", textContent: "Save settings" }), form = el("form", { className: "stack" }, ...f.nodes, own && el("label", { className: "field" }, "Your own variables", extra), own && el("p", { className: "dim small", textContent: "One per line, such as API_KEY=abc. Your code reads them as environment variables." }), ok);
      form.onsubmit = act(ok, async step => {
        const mine = {}; for (const l of extra.value.split("\n")) { if (!l.trim()) continue; const i = l.indexOf("="); if (i < 1) throw Error(`"${l.trim().split("=")[0]}" needs the form NAME=value`); mine[l.slice(0, i).trim()] = l.slice(i + 1); }
        await api("PUT", path + "/settings", JSON.stringify({ ...f.read(), extra: mine })); if (isOn(a) || a.state === "failed") say(await settle(name, step)); else note("Saved"); await redo();
      }, "Saving settings");
      const door = el("div", { className: "gap" }), folder = async f => { await work("Starting " + titled(a), async step => { await api("POST", path + "/folder", JSON.stringify({ folder: f })); if (isOn(a)) say(await settle(name, step)); }); await redo(); }; await access(door);
      const plugs = el("div"), usb = async () => {
        const { devices } = await api("GET", "/usb"); if (!plugs.isConnected && plugs.children.length) return;
        plugs.replaceChildren(...(own || a.wants_usb || a.usb.length ? [section("USB", ...(devices.length ? devices.map(d => toggle(d.name, a.usb.includes(d.id), async on => { await work("Starting " + titled(a), async step => { a.usb = (await api("POST", path + "/usb", JSON.stringify({ device: d.id, on }))).usb; if (isOn(a)) say(await settle(name, step)); }); await usb(); }, d.app && d.app !== a.name ? `${d.title} uses it` : [d.word, d.nodes[0]].filter(Boolean).join(", "))) : [el("p", { className: "dim", textContent: "Nothing is plugged in that an app could use. Drives are under Storage." })]), own && devices.length > 0 && brief("Your code finds it in USB_DEVICE.|If there are more, USB_DEVICES has them all, with spaces between. Unplugged and back in, the app starts again by itself."))] : []));
      }; await usb(); ctx.every(8000, async () => { if (plugs.isConnected && !plugs.contains(document.activeElement)) await usb(); });
      const doors = el("div"), ways = async p => {
        p = p || await api("GET", path + "/ports"); const say = x => { const t = x.state, base = `${x.kind.toUpperCase()} port ${x.port}. `; return base + (t.taken ? `${t.taken} has this one already, so it stays closed here.` : !t.home ? "Opens when the app is on." : t.outside ? `Open at home, and on the internet at ${p.address}.` : t.error ? `Open at home, not on the internet: ${t.error}. Or pass it on to ${p.me} in your router yourself.` : t.wanted && p.shared ? "Open at home only: your provider shares one internet address between several homes." : t.wanted ? "Open at home. Asking your router." : "Open at home."); };
        doors.replaceChildren(...(p.list.length || p.wrong.length ? [section("Ports it uses", brief("Open while the app is on, closed after."), ...p.wrong.map(t => el("div", { className: "alert", textContent: "Not opened: " + t })), ...p.list.map(x => !x.outside ? line(x.name || "Port " + x.port, say(x)) : toggle(`${x.name || "Port " + x.port}, open to the internet`, x.state.allowed, async on => { if (on && own && !await ask(`Open ${titled(a)} to the whole internet? Port ${x.port} has no VoidCloud login, so the app itself has to keep strangers out.`, "Open it")) throw Error("It stays closed"); await ways(await work("Changing the port", () => api("POST", path + "/ports", JSON.stringify({ key: x.key, outside: on })))); }, say(x))))] : []));
      }; await ways(); ctx.every(5000, async () => { if (doors.isConnected && !doors.contains(document.activeElement)) await ways(); });
      body.classList.add("settings"); body.replaceChildren(...[(own || s.fields.length > 0) && section("Settings of the app", form), section("Who can open it", door), plugs, doors, section("In VoidCloud", toggle("Sleep when nobody uses it", a.sleeps, async on => { await api("POST", path + "/sleep", JSON.stringify({ on })); await load(); }, a.sleeps || a.library ? "Opening it wakes it up in a few seconds|It only sleeps when memory runs low and nobody used it for 15 minutes." : "Not for apps that work in the background|It sleeps when memory runs low and nobody used it for 15 minutes."), line("Name", titled(a), button("Rename", () => rename(a, redo))), line("Picture and colour", "How it looks on your pages.", button("Change", () => dress(a, redo)))),
        (own || a.reads) && section("Your files", line("A folder it can read", a.folder ? `${a.folder.split("/").slice(1).join(" / ")} in Shared, to read only. The path is in SHARED_DIR.` : "Nothing. Choose a folder of Shared to let it read there.", el("div", { className: "row" }, a.folder && button("Take away", () => folder("")), button(a.folder ? "Change" : "Choose a folder", async () => { const f = await pickFolder(a.folder); if (f) await folder(f); })))), own && section("How it starts", line("Start command", a.start || (a.kind ? `Found by itself: ${a.kind}` : "Not known"), button("Change", async () => { const s = await ask("Start command. Leave it empty to let VoidCloud find out.", "Save and restart", a.start || "", "text", true); if (s !== false) { await work("Starting " + titled(a), async step => { await api("POST", path + "/startline", JSON.stringify({ start: s })); say(await settle(name, step)); }); await redo(); } })),
          /python|flask|fastapi|django|start/i.test(a.kind || "") && line("Packages", a.packages.length ? a.packages.join(", ") : a.needs === "python" ? "Those in its requirements.txt." : "None. If your code uses others than Python's own, add them here.", button("Change", choose)))].filter(Boolean));
    },
    code: () => coder(body, a, name, load),
    messages: async () => {
      const pre = output(), find = el("input", { type: "search", placeholder: "Show only lines with", ariaLabel: "Show only lines with" }), much = el("select", { ariaLabel: "How many lines" }, ...[300, 1000, 5000].map(n => el("option", { value: n, textContent: `Last ${n} lines` }))); let text = "";
      const show = () => { const w = find.value.toLowerCase(), l = w ? text.split("\n").filter(x => x.toLowerCase().includes(w)).join("\n") : text; pre.show(l || (text ? "No line has that in it." : "Nothing yet. What the app prints shows up here.")); }, follow = async () => { text = String(await api("GET", `${path}/logs?lines=${much.value}`)); if (ctx.alive()) show(); };
      find.oninput = show; much.onchange = act(null, follow); pre.className = "tall"; body.replaceChildren(el("div", { className: "row" }, find, much, el("span", { className: "grow" }), button("Copy", () => copyText(pre.textContent))), pre, el("p", { className: "dim small", textContent: "New messages appear by themselves." })); await follow(); ctx.every(2500, follow);
    },
    more: async () => {
      const file = el("input", { type: "file", accept: ".zip,.tgz,.gz,.tar,.py,.js,.sh,.html", hidden: true }); file.onchange = act(null, async step => { const f = file.files[0]; file.value = ""; if (!f) return; const zip = /\.(zip|tgz|tar|tar\.(gz|xz|bz2))$/i.test(f.name); say(await send(name, f, zip ? "" : "main" + f.name.slice(f.name.lastIndexOf(".")), step)); await redo(); }, "Uploading");
      const copy = el("input", { type: "file", accept: ".zip", hidden: true }); copy.onchange = act(null, async () => {
        const f = copy.files[0]; copy.value = ""; if (!f || !await ask(`Replace everything ${titled(a)} has saved with the copy ${f.name}?${f.name.startsWith(name + "-data") ? "" : " Its name doesn't look like a copy of this app."}`, "Replace data")) return;
        await work("Putting the data back", async step => { await upload(path + "/restore", f, n => step(n / f.size)); step(null, "Unpacking"); await settle(name, step); }); await redo(); note("The data is back", false, ["Undo", async () => { await work("Undoing", async step => { await api("POST", path + "/restore?undo=1"); await settle(name, step); }); await redo(); }]);
      });
      body.replaceChildren(copy, el("div", {}, ...[own && line("New version", "Upload a zip or a file to replace the code. Data and settings are kept.", button("Upload", () => file.click())), a.previous && line("Version before", "The code from before the last change. What it saved stays.", button("Go back", async () => { if (await ask(`Put back the version of ${titled(a)} from before the last update?`, "Go back")) await undo(); })),
        line("Put data back", "From a copy you downloaded here before. It replaces what the app has now.", button("Choose the copy", () => copy.click())), line("Data", "Everything the app has saved, as a zip file.", button("Download a copy", async () => { el("a", { href: (await api("POST", path + "/backup")).url, download: "" }).click(); })), line("Delete", "Removes the app and everything it saved.", button("Delete app", async () => { if (await drop(a)) go(""); }, "danger"))].filter(Boolean)), el("p", { className: "dim small", textContent: "Apps that are on start again by themselves when the box restarts." }), file);
    },
  };
  async function access(door) {
    const { people } = await api("GET", "/people"), list = Array.isArray(a.who), names = people.filter(p => !p.admin), pick = el("select", { ariaLabel: "Who can open it", className: "fit" }, ...[["people", "Everyone with an account"], ["admins", "Only admins"], ["some", "People I choose"], ["public", "Everyone on my network, without a login"]].map(([value, textContent]) => el("option", { value, textContent }))); pick.value = list ? "some" : a.who;
    const save = async who => { a = await api("POST", path + "/access", JSON.stringify(who)); await access(door); };
    pick.onchange = act(null, () => save({ who: pick.value === "some" ? [] : pick.value }));
    door.replaceChildren(...[pick, el("p", { className: "dim small", textContent: { public: "Anyone in your home can use it. VoidCloud doesn't ask who they are.", admins: "Nobody else sees it.", people: "They use the name and password they already have for VoidCloud." }[a.who] || "Admins can always open it." }),
      list && (names.length ? el("div", {}, ...names.map(p => toggle(p.name, a.who.includes(p.name), on => save({ who: on ? [...a.who, p.name] : a.who.filter(n => n !== p.name) })))) : el("p", {}, "There is nobody to choose yet. ", el("a", { href: "#/people", textContent: "Add a person" }))),
      own && toggle("Tell the app who is using it", a.tell, tell => save({ tell }), "It then gets your name with each request, but never your password")].filter(Boolean));
  }
  const fill = () => parts[tab](); draw(); view.append(top, tabs, body); await fill(); ctx.every(3000, load);
}

// --- the code of your own app: its files on the left, the open one on the right ---
let lastFile = {};
async function coder(body, a, name, head1) {
  const path = "/apps/" + name; let { files, whole } = await api("GET", path + "/tree"), open = "";
  const list = el("div", { className: "codefiles" }), text = el("textarea", { className: "tall", spellcheck: false, ariaLabel: "Code" }), title = el("strong", { className: "grow" }), key = p => name + "/" + p, clean = new Map(), dirty = p => drafts.has(key(p));
  const save = async (restart, step) => { const now = text.value, at = open; await upload(path + "/file" + q({ path: at, restart: restart ? 1 : 0 }), new Blob([now])); clean.set(at, now); if (text.value === now) drafts.delete(key(at)); draw(); if (!restart) return note("Saved. It is used the next time the app starts"); say(await settle(name, step)); await head1(); };
  const go = button("Save and restart", step => save(true, step), "main", "Saving " + titled(a)), only = button("Save", () => save(false));
  const draw = () => { title.textContent = open + (dirty(open) ? " (not saved)" : ""); list.replaceChildren(...files.map(f => { const b = el("button", { type: "button", className: "folderline", title: f.path }, fileIcon(f.path), el("span", { className: "grow", textContent: f.path }), dirty(f.path) && el("i", { className: "lamp zzz", title: "Not saved" })); b.setAttribute("aria-current", f.path === open); b.onclick = act(b, () => show(f.path)); return b; }), ...(whole ? [] : [empty("Only the first 500 files are shown.")])); };
  const show = async p => { if (!clean.has(p)) { try { clean.set(p, (await api("GET", path + "/file" + q({ path: p }))).text); } catch (e) { if (e.code !== 415) throw e; return note(e.message, true); } } open = lastFile[name] = p; text.value = drafts.get(key(p)) ?? clean.get(p); draw(); };
  const fresh = async () => { const n = await ask("Name of the new file, such as style.css or pages/about.html", "Create", ""); if (!n) return; if (files.some(f => f.path === n)) return show(n); await upload(path + "/file" + q({ path: n }), new Blob([])); ({ files, whole } = await api("GET", path + "/tree")); await show(n); text.focus(); };
  const erase = async () => { if (!await ask(`Delete ${open} from this app? This can't be undone.`, "Delete file")) return; ({ files, whole } = await api("DELETE", path + "/file" + q({ path: open }))); drafts.delete(key(open)); clean.delete(open); await show(files[0].path); };
  text.oninput = () => { const was = dirty(open); text.value === clean.get(open) ? drafts.delete(key(open)) : drafts.set(key(open), text.value); if (was !== dirty(open)) draw(); };
  text.onkeydown = e => { if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); text.setRangeText("    ", text.selectionStart, text.selectionEnd, "end"); text.oninput(); } else if (e.key === "Escape") go.focus(); else if (e.key === "s" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); go.click(); } };
  body.replaceChildren(el("div", { className: "coder" }, el("div", {}, list, button("New file", fresh)), el("div", { className: "gap" }, el("div", { className: "row" }, title, dots("Actions for this file", () => [{ text: "Delete this file", icon: "trash", danger: true, run: erase }]), only, go), text, el("p", { className: "dim small", textContent: "Escape, then Tab, leaves the code box." }))));
  const best = [lastFile[name], ...["main.py", "app.py", "server.py", "index.html", "main.js", "server.js", "index.js"], files.find(f => /\.(py|js|sh|html|pl)$/.test(f.path))?.path, files[0].path].find(p => p && files.some(f => f.path === p)); await show(best);
}

// --- the shop ---
const plus = async (a, what) => ready(await work("Installing " + a.title, async step => { if (a.tool && !(await api("GET", "/tools")).tools.find(t => t.id === a.tool).ready) await getTool(a.tool, "what it needs", step); step(null, "Starting"); const r = await api("POST", `/library/${a.id}/install`, JSON.stringify({ ...what, new: true })); return settle(r.name, step); }));
function install(a) {
  if (!a.settings.length) return plus(a, { name: a.installed.length ? a.id : short(a.title), title: a.title });
  const name = el("input", { value: a.title, maxLength: 60, required: true }), f = fields(a.settings), ok = el("button", { className: "main", textContent: "Install" }), form = el("form", { className: "stack" }, el("p", { className: "dim", textContent: a.about }), ...f.nodes, detail("More options", el("label", { className: "field" }, "Name", name)), ok), close = popup("Install " + a.title, form); close.box.classList.add("small-popup"); ok.focus();
  form.onsubmit = act(ok, async () => { close(); await plus(a, { name: short(name.value), title: name.value, settings: f.read().values }); });
}
let shelf = "";
async function library(view) {
  const body = el("div", { className: "filemain" }), side = el("nav", { className: "places", ariaLabel: "Kinds of apps" }), search = el("input", { type: "search", placeholder: "Search apps", ariaLabel: "Search apps" }), seen = {}, on = s => !["off", "installing"].includes(s);
  const item1 = x => { const big = !x.settings, have = big ? on(x.state) : x.installed.length > 0, to = big ? "#/apps/+extra/" + x.id : "#/apps/+library/" + x.id; return el("div", { className: "appcard shopcard" }, el("a", { className: "appmain", href: to }, appIcon(x), el("span", { className: "fmain" }, el("strong", { textContent: x.title }), el("span", { className: "dim small", textContent: x.about }), !big && !have && (x.fits === false || x.weak) && el("span", { className: "small needs", textContent: x.weak ? x.weak.split(",")[0] : "Not for this computer" }))), have ? el("a", { className: "button", href: big ? to : appLink({ name: x.installed[0] }), textContent: big ? "Manage" : "Open" }) : big ? el("a", { className: "button", href: to, textContent: x.state === "installing" ? "Installing" : "Set up" }) : x.fits !== false && !x.weak && button("Install", async () => install(x), "")); };
  const make = (pic, color, title, about, to) => el("div", { className: "appcard shopcard" }, el("a", { className: "appmain", href: "#/apps/" + to }, appIcon({ title, look: { icon: pic, color } }), el("span", { className: "fmain" }, el("strong", { textContent: title }), el("span", { className: "dim small", textContent: about }))));
  function draw() {
    if (!seen.apps || !seen.extras) return; const every = [...seen.apps.apps, ...seen.extras.extras], words = search.value.toLowerCase().split(/\s+/).filter(Boolean), fits = a => words.every(w => `${a.title} ${a.about} ${(a.store?.points || []).join(" ")}`.toLowerCase().includes(w)), SHELVES = seen.apps.shelves, placed = SHELVES.flatMap(s => s[2]), other = every.filter(a => !placed.includes(a.id)).map(a => a.id), shelves = [...SHELVES, ...(other.length ? [["other", "More", other]] : [])], now = words.length ? "" : shelf;
    const door = (id, text, pic) => { const b = el("a", { href: "#/apps/+library", onclick: e => { e.preventDefault(); shelf = id; search.value = ""; draw(); } }, icon(pic), el("span", { textContent: text })); if (id === now && !words.length) b.setAttribute("aria-current", "true"); return b; };
    side.replaceChildren(door("", "Everything", "grid"), ...shelves.map(([id, t]) => door(id, t, { daily: "calendar", media: "video", files: "files", network: "website" }[id] || "apps")), door("own", "Make your own", "code"));
    const can = a => !a.settings || a.fits !== false && !a.weak, front = seen.apps.front.map(i => every.find(a => a.id === i)).filter(a => a && !a.installed.length && a.fits !== false && !a.weak).slice(0, 2), parts = [!words.length && !now && front.length > 1 && section("", el("div", { className: "bigcards" }, ...front.map(x => el("a", { className: "bigcard " + appIcon(x).className.replace("appicon ", ""), href: x.installed.length ? appLink({ name: x.installed[0] }) : "#/apps/+library/" + x.id }, appIcon(x), el("strong", { textContent: x.title }), el("span", { textContent: x.about }), el("span", { className: "small go", textContent: x.installed.length ? "Open" : "Have a look" }))))), ...shelves.filter(([id]) => !now || now === id).map(([, t, ids]) => { const l = ids.map(i => every.find(a => a.id === i)).filter(a => a && fits(a) && (now || words.length || !front.includes(a) && can(a))); return l.length > 0 && section(t, el("div", { className: "appcards" }, ...l.map(item1))); }), !words.length && !now && every.some(a => !can(a)) && section("For stronger computers", el("div", { className: "appcards" }, ...every.filter(a => !can(a)).map(item1))), !words.length && (!now || now === "own") && section("Make your own", el("div", { className: "appcards" }, make("code", 7, "Write code", "Start from an example and change it in the browser.", "+new"), make("up", 1, "Upload a project", "A zip file, or one file of code or a web page.", "+upload"), make("website", 3, "From the internet", "A project from GitHub, or the address of a zip file.", "+fetch")))].filter(Boolean);
    body.replaceChildren(...(seen.apps.error ? [el("div", { className: "alert row" }, el("span", { className: "grow", textContent: seen.apps.error }), button("Try again", async () => { a(await api("GET", "/library")); }, ""))] : []), ...(parts.length ? parts : [empty("No app fits that. Try another word.")]));
  }
  search.oninput = draw; search.onkeydown = e => { if (e.key === "Enter") body.querySelector("a.appmain")?.click(); }; view.append(back(), head("Add an app", search), el("div", { className: "filepage shop" }, side, body)); const a = d => { seen.apps = d; draw(); }, b = d => { seen.extras = d; draw(); }; await Promise.all([live("/library", a), live("/extras", b)]);
}
async function shelfOne(view, id) {
  const { apps } = await api("GET", "/library"), a = apps.find(x => x.id === id); if (!a) throw Error("There is no such app"); const t = a.store, have = a.installed.length > 0, fact = (x, y) => el("div", { className: "fact" }, el("span", { className: "dim", textContent: x }), el("span", { textContent: y }));
  view.append(back("/+library", "Add an app"), el("div", { className: "apphead" }, appIcon(a), el("div", { className: "grow" }, el("h1", { textContent: a.title }), el("p", { className: "dim", textContent: a.about })), have && el("a", { className: "button main", href: "#/apps/" + a.installed[0], textContent: "Show" }), !(have && a.one) && a.fits && !a.weak && button(have ? "Add another" : "Install", async () => install(a), have ? "" : "main")), el("div", { className: "cols" },
    el("section", { className: "gap" }, el("h2", { textContent: "What it does" }), el("ul", { className: "points" }, ...(t.points.length ? t.points : [a.about]).map(p => el("li", {}, icon("tick"), p)))),
    el("section", { className: "panel" }, el("h2", { textContent: "Good to know" }), el("div", {}, (!a.fits || a.weak) && fact("This computer", a.weak || "Not made for this kind yet"), t.by && fact("Made by", t.by), fact("Who can open it", { public: "Everyone at home", admins: "Only admins at first" }[a.access] || "Everyone with an account"), fact("When nobody uses it", a.sleep ? "It sleeps" : "Stays on"), fact("Internet", t.needs || (t.web ? "Needed" : "Not needed")), t.memory && fact("Memory", t.memory), a.usb && fact("USB", { serial: "Uses a stick or printer you plug in", camera: "Uses a camera you plug in" }[a.usb] || "Uses what you plug in"), fact("Your files", a.reads ? `Reads the folder ${a.reads} in Shared, or another one you choose` : "It can't see them"), fact("Version", String(a.version))))));
}

// For projects that VoidCloud can't start by itself.
const starter = () => { const i = el("input", { maxLength: 500, placeholder: "python3 server.py", autocomplete: "off", spellcheck: false }), box = detail("It doesn't start by itself?", el("label", { className: "field" }, "Start command", i), el("p", { className: "dim small", textContent: "Only if it doesn't start by itself. Example: python3 server.py --port $PORT" })); return { box, value: () => i.value.trim(), open: () => { box.open = true; i.focus(); } }; };
const stuck = (start, fn) => async step => { try { await fn(step); } catch (e) { if (e.code === 400 && /start|which file|nothing here/i.test(e.message)) start.open(); throw e; } };
const TAKES = "Python, Node.js, web pages, scripts and programs built for this kind of computer just work. So does requirements.txt.";
// Something this box needs first, such as Node.js. Installs it, then tries the app again.
async function getTool(id, title, step) {
  await api("POST", "/tools/" + id);
  for (;;) { await wait(1500); let t; try { t = await api("GET", "/tools"); } catch (e) { if (e.lost) continue; throw e; } if (t.busy) { step(t.progress.percent == null ? null : t.progress.percent / 100, t.progress.text || "Installing " + title); continue; } const x = t.tools.find(x => x.id === id); if (!x.ready) throw Error(x.error || `${title} could not be installed`); return; }
}

function fetcher(view) {
  const url = el("input", { type: "url", required: true, maxLength: 1000, placeholder: "https://github.com/someone/project" }), name = el("input", { maxLength: 60, required: true, placeholder: "My app" }), ok = el("button", { className: "main", textContent: "Get it and start" }), start = starter(), form = el("form", { className: "stack" }, el("label", { className: "field" }, "Address", url), el("label", { className: "field" }, "Name", name), start.box, ok);
  url.onchange = () => { if (!name.value) name.value = (url.value.split(/[?#]/)[0].split("/").filter(Boolean).at(-1) || "").replace(/\.(git|zip|tar\.gz|tgz|py|js|sh|html)$/, "").slice(0, 60); };
  form.onsubmit = act(ok, stuck(start, async step => { const a = await api("POST", `/apps/${short(name.value)}/fetch`, JSON.stringify({ url: url.value.trim(), title: name.value, start: start.value() })); ready(await settle(a.name, step)); }), "Downloading");
  view.append(back("/+library", "Add an app"), head("Get an app from the internet"), section("", form, el("p", { className: "dim small", textContent: TAKES + " Only use code you trust. It can't see your files, but it can use your network." })));
}
function uploader(view) {
  const name = el("input", { maxLength: 60, required: true, placeholder: "My app" }), file = el("input", { type: "file", ariaLabel: "Code file or zip", required: true }), ok = el("button", { className: "main", textContent: "Upload and start" }), start = starter(), form = el("form", { className: "stack" }, el("label", { className: "field" }, "File", file), el("label", { className: "field" }, "Name", name), start.box, ok);
  file.onchange = () => { if (!name.value && file.files[0]) name.value = file.files[0].name.replace(/\.(tar\.gz|[^.]+)$/, ""); };
  form.onsubmit = act(ok, stuck(start, async step => { const f = file.files[0], zip = /\.(zip|tgz|tar|tar\.(gz|xz|bz2)|rar|7z)$/i.test(f.name), dot = f.name.lastIndexOf("."); ready(await send(short(name.value), f, zip ? "" : "main" + (dot > 0 ? f.name.slice(dot) : ""), step, { new: 1, title: name.value, start: start.value() })); }), "Uploading");
  view.append(back("/+library", "Add an app"), head("Upload a project"), section("", form, el("p", { className: "dim small", textContent: "A zip of your project, or just one file. " + TAKES + " To replace an app you already have, open it and look under More." })));
}

async function editor(view) {
  const name = el("input", { maxLength: 60, required: true, placeholder: "Name, such as My page", ariaLabel: "Name" }), text = el("textarea", { className: "tall", value: START["Web page"][1], spellcheck: false, ariaLabel: "Code" }), ok = el("button", { className: "main", textContent: "Save and start" });
  const kind = el("select", { ariaLabel: "Start with" }, ...Object.keys(START).map(textContent => el("option", { textContent }))); kind.value = "Web page"; let clean = text.value, was = kind.value;
  kind.onchange = act(null, async () => { if (text.value !== clean && !await ask("Replace what you wrote with this example?", "Replace")) { kind.value = was; return; } was = kind.value; clean = text.value = START[kind.value][1]; });
  text.onkeydown = e => { if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); text.setRangeText("    ", text.selectionStart, text.selectionEnd, "end"); } else if (e.key === "Escape") ok.focus(); else if (e.key === "s" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); form.requestSubmit(); } };
  const form = el("form", { className: "row" }, name, el("label", { className: "check" }, "Example", kind), ok); form.onsubmit = act(ok, async step => ready(await send(short(name.value), new Blob([text.value]), START[kind.value][0], step, { new: 1, title: name.value })), "Saving");
  view.append(back("/+library", "Add an app"), head("Write code"), section("", form, text, el("p", { className: "dim small", textContent: "Escape, then Tab, leaves the code box. You can add more files later." }))); name.focus();
}
