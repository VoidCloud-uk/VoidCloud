import { api, q, work, wait, meter, el, head, section, state, button, ask, note, output, ago, bytes, detail, chart, ring, panel, toggle, diary, live, copyText, brief } from "/ui.js";
import { lightPanel, phonePanel } from "/care.js";
import { showNews } from "/news.js";
import { menu, dots } from "/menu.js";
import { sheet, line, room, halves } from "/sheet.js";

// VoidCloud's own page on the internet.
function outsidePanel(first) {
  const body = el("div"), box = section("From outside", sheet(body)), set = async on => {
    if (on && !await ask("Put VoidCloud's login page on the internet? An admin's password then opens every file from anywhere. Use long passwords that you use nowhere else.", "Turn it on")) throw Error("It stays off");
    box.draw(await work(on ? "Opening the way in" : "Closing the way in", () => api("POST", "/panel", JSON.stringify({ on }))));
  };
  let seen = "", result = null; box.draw = p => {
    const now = JSON.stringify(p); if (now === seen) return; seen = now; const say = (t, c = "dim small") => el("p", { className: "sline " + c, textContent: t });
    body.replaceChildren(...[toggle("Open VoidCloud from the internet", p.on, set, "Your router is set up by itself"),
      p.on && p.url && line(null, "Its address", el("code", { textContent: p.url }), button("Copy", () => copyText(p.url)), button("Test it", async () => { result = await work("Knocking from outside, up to 2 minutes", () => api("POST", "/ports/test", JSON.stringify({ key: p.port + "/tcp" }))); seen = ""; box.draw(await api("GET", "/panel")); })),
      p.on && p.url && result && say(result.text, result.works ? "ok" : "bad"),
      p.on && !p.url && say(p.error ? `Not open yet: ${p.error}. Or pass on TCP port ${p.port} in your router yourself.` : p.shared ? "Your provider shares one address between several homes, so this can't work. Tailscale does." : "Asking your router.", p.error ? "bad" : "dim small"),
      p.on && p.url && el("div", { className: "sline" }, brief(`Encrypted. Your browser warns you once on each device.|The box made its certificate itself, and browsers don't know it. Before you go on, check that the browser's certificate details show this SHA-256 fingerprint:\n${p.mark}\nApps don't open this way yet, only VoidCloud itself.`))].filter(Boolean));
  }; box.draw(first); return box;
}

export default async function (view, ctx) {
  const wrong = el("div"), about = el("p", { className: "dim small" }), facts = el("p", { className: "sline dim small" }), rings = el("div", { className: "rings big" }), updates = el("div"), services = el("div", { className: "chips" }), past = el("div"), panels = el("div", { className: "panels" }), log = output(), problems = el("input", { type: "checkbox" }), pick = el("select", { ariaLabel: "Service" }, el("option", { value: "", textContent: "Everything" }));
  const logs = detail("Technical messages", el("div", { className: "row" }, pick, el("label", { className: "check" }, problems, "Problems only")), log);
  const TABS = { "": "Overview", check: "Check-up", history: "History", light: "Light and alerts", advanced: "Advanced" }, tab = TABS[ctx.path] ? ctx.path : "", tabs = el("nav", { className: "tabs", ariaLabel: "Parts of this page" }, ...Object.entries(TABS).map(([id, t]) => { const l = el("a", { href: "#/system" + (id && "/" + id), textContent: t }); if (id === tab) l.setAttribute("aria-current", "page"); return l; }));
  const cpu = chart("Processor"), mem = chart("Memory"), net = chart("Network", v => bytes(v) + "/s", 0), charts = el("div", { className: "charts" }, cpu, mem, net), lasthour = async () => { const { samples } = await api("GET", "/system/history"), at = i => samples.map(x => [x[0], x[i]]); cpu.set(at(1)); mem.set(at(2)); net.set(samples.map(x => [x[0], x[3] + x[4]])); };
  const power = button("Power", () => menu(power, [{ text: "Restart", icon: "again", run: async () => { if (await ask("Restart the box? Apps stop and come back in about 2 minutes.", "Restart box")) { await restart(); } } }, { text: "Shut down", icon: "power", danger: true, run: async () => { if (await ask("Shut down the box? To turn it on again, press its power button. If it has none, unplug it and plug it back in.", "Shut down box")) { await api("POST", "/system/shutdown"); note("Shutting down. Wait a minute before you unplug it."); } } }])); power.setAttribute("aria-haspopup", "menu");
  view.append(head("System", power),
    section("", tabs, ...(tab ? [] : [sheet(rings, facts)])), ...(tab ? [] : [wrong]), panels, ...(tab === "advanced" ? [section("", sheet(logs))] : []));
  if (tab === "history") { panels.remove(); view.append(section("The last hour", charts), section("What happened", past)); const story = r => past.replaceChildren(r.diary.length ? diary(r.diary) : el("p", { className: "dim", textContent: "Nothing yet. Restarts, updates, trouble and new apps will show up here." })), draw = () => Promise.all([live("/care/diary?n=60", story), lasthour()]); await draw(); return ctx.every(20000, draw); }
  if (tab === "check") {
    const list = el("div", { className: "notices" }), sum = el("h2"), LAMP = { good: "on", bad: "off", ask: "ask" };
    const show = r => { const bad = r.checks.filter(c => c.how === "bad").length, more = r.checks.filter(c => c.how === "ask").length; sum.textContent = bad ? `${bad} ${bad === 1 ? "thing needs" : "things need"} your attention` : more ? `All is well, ${more} ${more === 1 ? "thing" : "things"} could be better` : "All is well";
      list.replaceChildren(...r.checks.map(c => el("div", { className: "row" }, el("i", { className: "lamp " + LAMP[c.how], role: "img", ariaLabel: { good: "Good", bad: "Needs attention", ask: "Could be better" }[c.how] }), el("div", { className: "grow" }, el("strong", { textContent: c.title }), el("div", { className: "dim small", textContent: c.text })), c.do && el("a", { className: "button", href: "#/" + c.page, textContent: c.do })))); };
    panels.remove(); view.append(section("", el("div", { className: "head" }, sum, button("Look again", async () => show(await api("GET", "/safety")))), list)); await live("/safety", show); return ctx.every(30000, () => live("/safety", show));
  }
  const start = what => async () => { await api("POST", "/system/updates/" + what); await loadUpdates(); };
  // Waits until the box has gone and come back.
  const restart = () => work("Restarting the box", async step => {
    const before = (await api("GET", "/system")).uptime_seconds; await api("POST", "/system/restart"); const end = Date.now() + 6 * 60000; let gone = false;
    while (Date.now() < end) { await wait(3000); try { const s = await api("GET", "/system"); if (gone || s.uptime_seconds < before) return note("The box is back"); } catch (e) { if (!gone) { gone = true; step(null, "Waiting for the box to come back"); } } }
    throw Error("The box has not come back after 6 minutes. Check its light and cable.");
  });
  // VoidCloud itself: which version, what is new, and the way back.
  const own = el("div"); let care;
  async function loadOwn() {
    const r = await api("GET", "/system/release"); if (!ctx.alive()) return;
    if (r.busy) { const p = r.progress.percent, m = meter((p || 0) / 100, "Update"); own.replaceChildren(line("again", "A new version is being put in place", "Leave the box on"), room(r.progress.text || "Unpacking", p == null ? "" : p + "%", m)); return; }
    const arrive = async (was, step) => { const end = Date.now() + 7 * 60000; while (Date.now() < end) { await wait(2500); let s; try { s = await api("GET", "/system/release"); } catch (e) { if (e.code === 404) return location.reload(); step(null, "Waiting for VoidCloud to come back"); continue; } if (s.busy) { step((s.progress.percent || 0) / 100, s.progress.text || "Starting"); continue; } if (s.version !== was.version || s.sum !== was.sum) return location.reload(); if (s.back_error || s.error && s.error !== was.error) throw Error(s.back_error || s.error); } throw Error("VoidCloud has not come back after 7 minutes. Check that the box is on."); };
    const everything = was => work("Updating everything", async step => {
      try { await api("POST", "/system/all"); } catch (e) { if (e.code !== 409) throw e; } const end = Date.now() + 40 * 60000;
      while (Date.now() < end) {
        await wait(1500); let s; try { s = await api("GET", "/system/all"); } catch (e) { if (e.code && e.code !== 502) throw e; step(null, "Waiting for VoidCloud to come back"); continue; }
        if (s.busy) { step(s.part == null ? null : s.part / 100, s.text); continue; }
        const now = (await api("GET", "/system/release")).version; if (s.bad.length) throw Error("Not everything worked. " + s.bad.join(". "));
        note(now !== was ? `VoidCloud ${now} is here` : s.done.length ? `Updated: ${s.done.join(", ")}` : "Everything is the newest already"); if (now !== was) return setTimeout(() => location.reload(), 1200); await loadOwn(); return;
      } throw Error("This takes too long. Look here again later.");
    });
    const back = async () => {
      if (!await ask(`Go back to ${r.previous}? Files, apps and settings stay. It takes about a minute.`, "Go back")) return;
      await work("Going back to " + r.previous, async step => { await api("POST", "/system/release/back"); await arrive(r, step); });
    };
    const few = [r.news.length > 0 && { text: "What's new", icon: "star", run: () => showNews(r) }, r.previous && { text: `Go back to ${r.previous}`, icon: "back", run: back }].filter(Boolean);
    own.replaceChildren(...[line("apps", "VoidCloud " + (r.version || "unknown"), r.next ? `${r.next.version} is ready${r.next.title ? ": " + r.next.title : ""}. ${care.self ? "It installs by itself at night" : ""}` : r.looked ? `The newest version, checked ${ago(r.looked)}` : "It and its apps come from GitHub", button("Update everything", () => everything(r.version), "main"), few.length > 0 && dots("Actions for VoidCloud", () => few)),
      r.next && r.next.points.length > 0 && el("div", { className: "sline" }, el("ul", { className: "points" }, ...r.next.points.map(p => el("li", { textContent: p })))), r.error && el("p", { className: "sline bad", textContent: "The last update did not work: " + r.error })].filter(Boolean));
  }
  let busy = false, seen = "";
  async function loadUpdates() {
    const u = await api("GET", "/system/updates"), n = u.packages.length, now = JSON.stringify(u); busy = !!u.busy; if (now === seen) return; seen = now;
    const text = u.busy ? (u.busy === "check" ? "Looking for updates" : "Installing updates. This can take a while, so leave the box on") : u.error ? el("span", { className: "bad small", textContent: "The last update failed: " + u.error }) : !u.checked ? "The box looks by itself once a day" : n ? `${n} ${n === 1 ? "update" : "updates"} ready: ${u.packages.slice(0, 12).join(", ")}${n > 12 ? " and more" : ""}` : `Up to date, checked ${ago(u.checked)}`;
    updates.replaceChildren(line("system", "Debian", text, !u.busy && !n && button("Check now", start("check")), !u.busy && n > 0 && button("Install", async () => { if (await ask(`Install ${n} Debian ${n === 1 ? "update" : "updates"}? Don't cut the power while it runs.`, "Install updates")) await start("install")(); })));
    if (u.busy) { const p = u.progress?.percent, m = meter((p || 0) / 100, "Updates"); if (p == null) { m.classList.add("moving"); m.firstChild.style.width = ""; } updates.append(room(u.progress?.text || "Starting", p == null ? "" : p + "%", m)); }
    if (u.log) { const o = output(); o.classList.add("small"); updates.append(el("div", { className: "sline" }, o)); o.show(u.log); o.scrollTop = o.scrollHeight; }
  }
  const loadLog = async () => log.show(await api("GET", "/system/logs" + q({ service: pick.value, problems: problems.checked ? 1 : 0 })) || "Nothing logged.");
  pick.onchange = problems.onchange = () => loadLog().catch(e => note(e.message, true));
  if (tab === "light") { const c = await api("GET", "/care"); if (!c.lamp) { panels.append(phonePanel(c)); return; } const l = lightPanel(c); panels.append(l, phonePanel(c)); return ctx.every(20000, async () => { const n = await api("GET", "/care"); if (!l.contains(document.activeElement)) l.draw(n); }); }
  const [s, v] = await Promise.all([api("GET", "/system"), api("GET", "/system/services"), !tab && loadUpdates()]), safe = !tab && await api("GET", "/safety");
  about.textContent = `${s.host}, Linux ${s.kernel}, VoidCloud ${s.version || "unknown version"}`;
  services.append(...v.services.map(x => el("span", { className: "service" }, el("i", { className: "lamp " + (x.state === "running" ? "on" : x.state === "failed" ? "off" : "") }), x.title, x.state !== "running" && state(x.state)))); pick.append(...v.services.map(x => el("option", { value: x.id, textContent: x.title })));
  const numbers = s => { const m = s.memory_mb, d = s.disk_gb, up = s.uptime_seconds; rings.replaceChildren(ring(1 - d.free / d.total, Math.round((1 - d.free / d.total) * 100) + "%", "Disk", `${bytes(d.free * 1e9)} of ${bytes(d.total * 1e9)} free`), ring(1 - m.available / m.total, Math.round((1 - m.available / m.total) * 100) + "%", "Memory", `${m.available} of ${m.total} MB free`), ring(s.cpu_percent / 100, s.cpu_percent + "%", "Processor", "load " + s.load.toFixed(2))); facts.textContent = `On since ${new Date(Date.now() - up * 1000).toLocaleString([], { weekday: "long", hour: "2-digit", minute: "2-digit", day: "numeric", month: "long" })}${m.squeezed > 4 ? `. ${m.squeezed} MB of idle memory is squeezed into ${m.into} MB` : ""}`; };
  const saved = el("div", { className: "gap" }), squeezed = c => { const s = c.saved || {}; saved.replaceChildren(el("p", { className: "dim small", textContent: s.at ? `Last time ${ago(s.at)}: ${s.programs} ${s.programs === 1 ? "program" : "programs"} squeezed, ${s.free_before} MB free before and ${s.free_after} MB after. ${s.kept_mb} MB now takes ${s.into_mb} MB.` : "It starts by itself when more than half of the memory is in use." }), el("div", { className: "row" }, button("Make room now", async () => { const r = await api("POST", "/care/squeeze"); note(r.programs ? `Squeezed ${r.programs} programs` : "Nothing idle enough yet. Try again in a few minutes"); squeezed({ saved: r }); }))); };
  // Everything that went wrong, with what to send when you ask for help.
  const trouble = r => { const open = new Set([...wrong.querySelectorAll("details[open]")].map(d => d.dataset.id)); wrong.replaceChildren(...(r.problems.length ? [section("Problems", el("div", { className: "head" }, el("p", { className: "dim small grow", textContent: "Asking someone for help? Send them the report." }), button("Copy report", async () => copyText(await api("GET", "/help/report")), "main"), button("Clear list", async () => trouble(await api("DELETE", "/system/problems")))),
    sheet(...r.problems.slice(0, 20).map(p => { const d = detail(`${p.where}: ${p.text}`, el("pre", { className: "small", textContent: p.detail || "Nothing more is known." }), el("div", { className: "row end" }, button("Solved", async () => trouble(await api("DELETE", "/system/problems" + q({ id: p.id })))))); d.dataset.id = p.id; d.open = open.has(p.id); d.classList.add("problem"); d.firstChild.append(el("span", { className: "dim small", textContent: ` ${ago(p.at)}${p.times > 1 ? `, ${p.times} times` : ""}` })); return d; })))] : [])); };
  numbers(s);
  care = await api("GET", "/care"); if (!care.lamp) tabs.querySelector('[href="#/system/light"]').textContent = "Alerts"; const set = (key, on) => api("PUT", "/care", JSON.stringify({ [key]: on }));
  if (tab === "advanced") { panels.append(panel("Memory saver", toggle("Squeeze programs that do nothing", care.saver, on => set("saver", on), "Makes room for bigger apps. They wake up by themselves"), saved), panel("Services", services, about)); squeezed(care); ctx.every(20000, () => api("GET", "/care").then(squeezed)); ctx.every(10000, () => logs.open && loadLog()); logs.ontoggle = () => { if (logs.open) loadLog().catch(e => note(e.message, true)); }; return; }
  const way = outsidePanel(await api("GET", "/panel")); ctx.every(5000, async () => { const p = await api("GET", "/panel"); if (!way.contains(document.activeElement)) way.draw(p); });
  panels.replaceWith(halves([section("Updates", sheet(own, updates)), way], [section("Automatic updates", sheet(toggle("VoidCloud", care.self, async on => { await set("self", on); care.self = on; await loadOwn(); }, "At night, while nobody uses it. If a version doesn't start, the one before comes back"), toggle("Ready-made apps", care.auto, on => set("auto", on), "While nobody uses them. Data and settings are kept"), toggle("Debian", safe.updates, on => api("PUT", "/safety", JSON.stringify({ updates: on })), "Between 3 and 5. Don't pull the plug then")))]));
  ctx.every(5000, loadOwn); await Promise.all([loadOwn(), live("/system/problems", trouble)]); ctx.every(4000, async () => numbers(await api("GET", "/system"))); ctx.every(20000, () => live("/system/problems", trouble));
  let n = 0; ctx.every(3000, async () => { if (busy || n++ % 10 === 9) await loadUpdates(); });
}
