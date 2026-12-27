// The big apps: network drive, torrents, TV streaming, VPN, ad blocker. Shown inside the Apps page.
import { toggle, detail, api, session, el, head, section, state, button, ask, act, work, wait, note, output, popup, copyText, brief } from "/ui.js";
import { appIcon, icon } from "/icons.js";
import { adblock, vpn } from "/homenet.js";
import { mesh } from "/mesh.js";
const host = location.hostname, KEEP = "Your files stay where they are.";
const MORE = {  // what it does, and [name, text] for what is good to know
  netdrive: [["Your files in File Explorer and Finder", "A shared folder, and a private one for everyone", "Time Machine backups for Macs"], ["Memory", "About 15 MB"], ["Login", "Your VoidCloud name and password"]],
  torrents: [["Add a torrent file or a magnet link", "Films and music show up in Videos and Music", "Opens right inside VoidCloud"], ["Runs", "Transmission, much lighter than qBittorrent"], ["Who can use it", "Admins, unless you open it to everyone"]],
  tv: [["Your films, music and photos on the TV", "Works with most smart TVs, PlayStation, Xbox and VLC"], ["Shows", "The folders Media and Downloads in Shared"], ["Login", "None: everyone at home can play them"]],
  vpn: [["Your files, apps and cameras from anywhere", "A private tunnel, so strangers see nothing", "Add a phone by scanning a code"], ["Memory", "Almost none"], ["Router", "One open port, and this page asks for it"], ["Runs", "WireGuard"]],
  tailscale: [["One private network for all your devices", "Works without touching your router"], ["You need", "A free Tailscale account"], ["Memory", "30 to 50 MB"], ["Download", "About 30 MB from pkgs.tailscale.com"]],
  netbird: [["One private network for all your devices", "Open source, also with your own server"], ["You need", "A free NetBird account, or your own server"], ["Memory", "30 to 50 MB"], ["Download", "About 15 MB from pkgs.netbird.io"], ["Together with Tailscale", "No, turn on one of the two"]],
  adblock: [["Fewer ads and trackers on phones, TVs and apps", "Counts what it blocked", "You choose which devices use it"], ["Memory", "About 12 MB"], ["Can't block", "Ads inside YouTube"]],
};
const on = s => !["off", "installing"].includes(s);
export const card = x => el("div", { className: "card" }, el("div", { className: "cardhead" }, appIcon(x), el("strong", { className: "grow", textContent: x.title }), on(x.state) && state(x.state)), el("p", { className: "dim small", textContent: x.about }), el("a", { className: "button" + (on(x.state) ? "" : " main"), href: "#/apps/+extra/" + x.id, textContent: on(x.state) ? "Show" : x.state === "installing" ? "Installing" : "Set up" }));
const address = text => el("div", { className: "row" }, el("code", { textContent: text }), button("Copy", () => copyText(text)));
const steps = (title, ...lines) => el("div", { className: "card" }, el("h2", { textContent: title }), el("ol", {}, ...lines.map(l => el("li", {}, l))));

// Asks for the password you log in with, then calls then(JSON).
function mine(okText, then) {
  if (session.key) throw Error("Log in with your account first. This page is open with the box's key.");
  const p = el("input", { type: "password", autocomplete: "current-password", required: true }), ok = el("button", { className: "main", textContent: okText }), form = el("form", { className: "stack" }, el("p", { className: "dim", textContent: "Everyone uses the drive with their own VoidCloud name and password." }), el("label", { className: "field" }, "Your VoidCloud password", p), ok), close = popup("Network drive", form); close.box.classList.add("small-popup");
  form.onsubmit = act(ok, async () => { const body = JSON.stringify({ password: p.value }); await then(body); close(); }); p.focus();
}
// How to open the drive. Also on the account page.
export async function drive(box) {
  const d = await api("GET", "/netdrive"), again = () => drive(box); if (!d.on) { box.replaceChildren(); return false; }
  const set = on => api("POST", "/netdrive/timemachine", JSON.stringify({ on })), tm = d.ready && steps("Time Machine", ...(d.timemachine ? ["On your Mac open System Settings, General, Time Machine.", `Press Add Backup Disk and choose TimeMachine-${session.user} on VoidCloud.`, "Tick Encrypt Backup. The first backup is slow. Leave the Mac plugged in overnight."] : ["Your Mac backs itself up here, up to 1 TB. Only you can open it."]));
  if (tm) tm.append(el("div", { className: "row" }, d.timemachine ? button("Turn off", async () => { if (await ask("Stop your Mac backing up here? The backup so far stays until you erase it.", "Turn off")) { await work("Turning off", () => set(false)); await again(); } }) : button("Turn on", async () => { await work("Making room for your Mac", () => set(true)); await again(); }, "main"),
    !d.timemachine && d.backup && button("Erase old backup", async () => { if (await ask("Erase your Mac's backup from this box? This can't be undone.", "Erase")) { await api("DELETE", "/netdrive/timemachine"); await again(); note("Erasing it in the background"); } }, "danger")));
  box.className = "gap"; box.replaceChildren(el("p", { textContent: d.ready ? "Log in with your VoidCloud name and password." : d.off ? "You turned the drive off for your account." : "Type your password once to switch it on for you." }),
    el("div", { className: "row" }, d.ready ? button("Turn off for me", async () => { if (await ask("Turn the drive off for your account? " + KEEP, "Turn off for me")) { await api("DELETE", "/netdrive/access"); await again(); } }) : button("Turn on for me", () => mine("Turn on", async body => { await work("Turning on", () => api("POST", "/netdrive/access", body)); note("Your drive is ready"); await again(); }), "main")),
    ...(d.ready ? [el("p", { className: "dim small", textContent: "Deleted files stay in Trash on the Files page for 30 days. Not on USB drives." })] : []),
    ...(d.ready ? [el("div", { className: "cards" },
      steps("Windows", "Open File Explorer and right-click This PC, then choose Map network drive.", el("span", {}, "Folder: ", address(`\\\\${host}\\Shared`)), el("span", {}, "Your private files: ", address(`\\\\${host}\\private-${session.user}`)), `Tick "Connect using different credentials". User name: ${session.user}. Password: the one you use for VoidCloud.`),
      steps("Mac", "In Finder, look for VoidCloud under Network. Or press ⌘K and type the address.", el("span", {}, "Address: ", address(`smb://${host}/Shared`)), el("span", {}, "Your private files: ", address(`smb://${host}/private-${session.user}`)), `Name: ${session.user}. Password: the one you use for VoidCloud.`),
      tm,
      steps("Phone", "iPhone: Files app, the three dots, Connect to Server.", "Android: any file manager with SMB, such as Cx or Solid Explorer.", el("span", {}, "Server: ", address(host))))] : []));
  return true;
}

export async function extra(view, ctx, id) {
  let r = await api("GET", "/extras"), x = r.extras.find(e => e.id === id); if (!x) throw Error("There is no such app");
  const top = el("div"), body = el("div"), log = output(), logs = el("section"), box = detail("Technical messages", log); let shown = "", waiting = false;
  async function follow() {  // the bar for installing; it carries on if you leave the page
    if (waiting) return; waiting = true;
    try {
      await work("Installing " + x.title, async step => { for (let miss = 0; ;) { await wait(1500); let n; try { n = await api("GET", "/extras"); miss = 0; } catch (e) { if (++miss > 20) throw e; continue; } r = n; x = r.extras.find(e => e.id === id); if (x.state !== "installing") break; const p = r.progress; step(p.percent == null ? null : p.percent / 100, p.text); } });
      if (x.error) { box.open = true; throw Error(x.error); } note(`${x.title} is ${x.state === "running" ? "ready" : "installed, but not running yet"}`);
    } finally { waiting = false; if (ctx.alive()) await draw(); }
  }
  const start = async pass => { await api("POST", `/extras/${id}/on`, JSON.stringify(pass || {})); x.state = "installing"; await draw(); act(null, follow)(); };
  const setUp = button(x.error ? "Try again" : "Install and turn on", async () => {
    if (session.key) throw Error("Log in with your account first. This page is open with the box's key.");
    if (id === "netdrive") return mine("Install", async body => { await start(JSON.parse(body)); });
    return start();
  }, "main");
  async function draw() {
    shown = x.state; const live = on(x.state), web = "#/apps/+torrents/open";
    top.replaceChildren(el("p", {}, el("a", { href: "#/apps", textContent: "All apps" })), head(x.title, ...[live && button("Turn off", async () => { if (await ask(`Turn off ${x.title}? ${KEEP}`, "Turn off")) { await work("Turning off " + x.title, () => api("POST", `/extras/${id}/off`)); await load(); await draw(); } }), live && x.state !== "running" && button("Start again", () => start(), "main"), live && id === "torrents" && el("a", { className: "button main", href: web, textContent: "Open" })].filter(Boolean)), el("p", { className: "row" }, state(x.state), el("span", { className: "dim small", textContent: x.about })), ...(x.error ? [el("div", { className: "alert serious", textContent: `It could not be installed: ${x.error}` })] : []));
    body.replaceChildren(); logs.hidden = !(live || x.error || x.state === "installing");
    if (x.state === "installing") body.append(section("", el("p", { textContent: id === "adblock" ? "Starting it takes a moment." : id === "tailscale" || id === "netbird" ? `Downloading from ${x.title} takes a few minutes. You can leave this page.` : "Installing takes several minutes. You can leave this page." })));
    else if (!live) {
      const [points, ...facts] = MORE[id]; top.replaceChildren(el("p", {}, el("a", { href: "#/apps/+library", textContent: "Add an app" })), el("div", { className: "apphead" }, appIcon(x), el("div", { className: "grow" }, el("h1", { textContent: x.title }), el("p", { className: "dim", textContent: x.about })), setUp), ...(x.error ? [el("div", { className: "alert serious", textContent: `It could not be installed: ${x.error}` })] : []));
      body.append(el("div", { className: "cols" }, el("section", { className: "gap" }, el("h2", { textContent: "What it does" }), el("ul", { className: "points" }, ...points.map(p => el("li", {}, icon("tick"), p)))),
        el("section", { className: "panel" }, el("h2", { textContent: "Good to know" }), el("div", {}, ...facts.map(([a, b]) => el("div", { className: "fact" }, el("span", { className: "dim", textContent: a }), el("span", { textContent: b })))))));
    }
    else if (id === "netdrive") { const b = el("div"); body.append(section("Connect", b)); await drive(b); body.append(section("Other people", el("p", {}, "Everyone in ", el("a", { href: "#/people", textContent: "People" }), " gets their own login, after they logged in to VoidCloud once."), el("p", { textContent: r.drive_people.length ? "Ready to use it: " + r.drive_people.join(", ") : "" }))); }
    else if (id === "torrents") body.append(section("How it works", el("p", { textContent: "Press Open, then add a torrent file or a magnet link." }), el("p", {}, "Downloads land in ", el("a", { href: "#/files/shared/Downloads", textContent: "Shared / Downloads" }), ", and videos and music show up in ", el("a", { href: "#/video", textContent: "Videos" }), " and ", el("a", { href: "#/audio", textContent: "Music" }), "."), brief("Others in a torrent can see your internet address.|Two download at a time. Each stops sharing after it uploaded as much as it downloaded. Only download what you are allowed to."), toggle("Everyone with an account may use it", r.torrents_all, async all => { await api("POST", "/extras/torrents/all", JSON.stringify({ all })); r.torrents_all = all; }, "Otherwise only admins")));
    else if (id === "vpn") await vpn(body, ctx);
    else if (id === "tailscale" || id === "netbird") { const upd = button("Get the newest version", () => start()); await mesh(body, ctx, id, async () => { await load(); await draw(); }); body.append(section("", el("div", { className: "row" }, upd))); }
    else if (id === "adblock") await adblock(body, ctx);
    else body.append(section("How it works", r.tv_all ? el("p", { textContent: "Your TV can see all videos, music and photos in Shared." }) : el("p", {}, "Your TV can see what is in ", el("a", { href: "#/files/shared/Media", textContent: "Shared / Media" }), " and in Downloads. Videos anywhere else in Shared are not shown."),
      el("div", { className: "row" }, button(r.tv_all ? "Only show Media and Downloads" : "Show everything in Shared", async () => { const all = !r.tv_all; if (all && !await ask("Show everything in Shared? Anyone at home can then see it without a password. Private files stay private.", "Show everything")) return; await work("Telling the TV app", () => api("POST", "/extras/tv/all", JSON.stringify({ all }))); await load(); await draw(); note("Saved. It can take a while until your TV shows all of it."); }, r.tv_all ? "" : "main")), el("p", { textContent: "On your TV, open the media player or sources and choose VoidCloud." }), brief("Everyone at home can play this, without a password.|A video doesn't play? Then your TV doesn't know its format. The box is too slow to convert it. In VLC, look under Local Network, Universal Plug'n'Play.")));
  }
  async function load() { r = await api("GET", "/extras"); x = r.extras.find(e => e.id === id); }
  const tail = async () => { if (!logs.hidden && box.open) log.show((await api("GET", `/extras/${id}/logs`)).trim() || "Nothing yet."); };
  logs.append(box); box.open = !!x.error; view.append(top, body, logs); await draw(); if (x.state === "installing") act(null, follow)(); await tail();
  box.ontoggle = () => tail().catch(() => {}); ctx.every(4000, tail); ctx.every(5000, async () => { if (waiting) return; await load(); if (x.state !== shown) { await draw(); if (x.state === "installing") act(null, follow)(); } });
}
