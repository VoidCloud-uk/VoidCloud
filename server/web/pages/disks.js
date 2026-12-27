import { analyser } from "/storage.js";
import { dots } from "/menu.js";
import { api, work, el, head, section, item, num, button, ask, note, bytes, ago, stat, meter } from "/ui.js";

export default async function (view, ctx) {
  const drives = el("div"), usage = el("div"); let last = "";
  view.append(head("Storage"), drives, usage);

  async function load() { const { disks } = await api("GET", "/disks"), now = JSON.stringify(disks); if (now !== last) { last = now; drives.replaceChildren(...disks.map(drive)); if (!disks.some(d => !d.system)) drives.append(el("p", { className: "dim small", textContent: "Plug in a USB drive and it will appear here." })); } }
  const job = (d, what) => async () => work({ health: "Reading the drive's health", test: "Starting the self-test", eject: "Saving everything and ejecting" }[what] || "Opening the drive", async () => { const r = await api("POST", `/disks/${d.name}/${what}`); if (r.message) note(r.message); await load(); });
  function drive(d) {
    const s = d.smart, box = section("", el("div", { className: "head" }, el("div", {}, el("h2", { textContent: d.model }), el("p", { className: "dim small", textContent: `${bytes(d.size)} ${d.bus} drive${d.system ? ", used by the system" : ""}` })),
      s.updated && dots(`Actions for ${d.model}`, () => [{ text: "Check health now", icon: "again", run: job(d, "health") }, { text: "Test the drive", icon: "check", run: job(d, "test") }]), !d.system && d.name.startsWith("sd") && button("Eject", async () => { if (await ask(`Eject ${d.model}? Wait for the "Safe to unplug" message before you pull it out.`, "Eject")) await job(d, "eject")(); })));
    box.classList.add("panel");
    if (s.updated) {
      const bad = (s.reallocated || 0) + (s.pending || 0), health = stat("Health", s.healthy === false ? "Failing" : bad ? "Worn" : "Good", s.healthy === false ? "Copy your files off now" : bad ? `${bad} damaged sectors` : "no damaged sectors"); if (s.healthy === false || bad) health.children[1].className = "bad";
      box.append(el("div", { className: "stats" }, health, stat("Temperature", s.temperature != null ? s.temperature + " °C" : "–", s.temperature >= 50 ? "too warm" : "normal"), stat("Switched on for", (s.hours / 8766).toFixed(1) + " years", `checked ${ago(s.updated)}`)),
        /fail|error/i.test((s.tests?.[0]?.result || "").replace(/without error/i, "")) && el("p", { className: "bad small", textContent: `Last test: ${s.tests[0].result.toLowerCase()}.` }) || "");
    }
    if (s.testing != null) { const m = meter(1 - s.testing / 100, "Self-test"); m.classList.add("grow"); box.append(item("Self-test", m, num(`${100 - s.testing}% done`))); }
    const apart = d.parts.some(p => p.mounted === "/srv/data"), seen = new Set();
    for (const p of d.parts.filter(p => d.system ? p.used != null && !p.mounted.startsWith("/boot") && (p.mounted !== "/" || !apart || p.used / p.space > .85) && !seen.has(p.mounted) && seen.add(p.mounted) : true)) {
      const name = d.system ? { "/": apart ? "System" : "System and your data", "/srv/data": "Your data" }[p.mounted] || p.mounted : p.label || p.name, folder = p.mounted?.match(/^\/srv\/data\/voidcloud\/files\/([^/]+)$/)?.[1];
      const line = item(folder ? el("a", { href: "#/files/shared/" + encodeURIComponent(folder), textContent: name }) : name, !p.type && el("span", { className: "dim small", textContent: "not formatted" }));
      if (p.used != null) { const m = meter(p.used / p.space, name); m.classList.add("grow"); line.append(m, num(`${bytes(p.used)} of ${bytes(p.space)}`)); } else line.append(num(bytes(p.size)));
      if (!d.system && !p.mounted && p.type) line.append(button("Open", job(d, "open/" + p.name), "main"));
      box.append(line);
    }
    return box;
  }
  // The drive only reports how far a self-test is when asked, so ask now and then.
  ctx.every(20000, async () => { for (const d of JSON.parse(last)) if (d.smart.testing != null) await api("POST", `/disks/${d.name}/health`); });
  ctx.every(8000, load); await load(); await analyser(usage, ctx);
}
