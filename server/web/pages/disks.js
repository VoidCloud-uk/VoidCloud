import { analyser } from "/storage.js";
import { dots } from "/menu.js";
import { sheet, line, badge, room } from "/sheet.js";
import { api, work, el, head, button, ask, note, bytes, ago, meter } from "/ui.js";

export default async function (view, ctx) {
  const drives = el("section", { className: "halves drives" }), usage = el("div"); let last = "";
  view.append(head("Storage"), drives, usage);

  async function load() { const { disks } = await api("GET", "/disks"), now = JSON.stringify(disks); if (now !== last) { last = now; drives.replaceChildren(...disks.map(drive)); if (!disks.some(d => !d.system)) drives.append(el("p", { className: "dim small", textContent: "Plug in a USB drive and it will appear here." })); } }
  const job = (d, what) => async () => work({ health: "Reading the drive's health", test: "Starting the self-test", eject: "Saving everything and ejecting" }[what] || "Opening the drive", async () => { const r = await api("POST", `/disks/${d.name}/${what}`); if (r.message) note(r.message); await load(); });
  function drive(d) {
    const s = d.smart, bad = (s.reallocated || 0) + (s.pending || 0), failing = s.healthy === false, lines = [line("disks", [d.model, s.updated && badge(failing ? "Failing" : bad ? "Worn" : "Healthy", failing || bad ? "bad" : "ok")].filter(Boolean), `${bytes(d.size)} ${d.bus} drive${d.system ? ", holds VoidCloud" : ""}`,
      !d.system && d.name.startsWith("sd") && button("Eject", async () => { if (await ask(`Eject ${d.model}? Wait for the "Safe to unplug" message before you pull it out.`, "Eject")) await job(d, "eject")(); }),
      s.updated && dots(`Actions for ${d.model}`, () => [{ text: "Check health now", icon: "again", run: job(d, "health") }, { text: "Test the drive", icon: "check", run: job(d, "test") }]))];
    const apart = d.parts.some(p => p.mounted === "/srv/data"), seen = new Set();
    for (const p of d.parts.filter(p => d.system ? p.used != null && !p.mounted.startsWith("/boot") && (p.mounted !== "/" || !apart || p.used / p.space > .85) && !seen.has(p.mounted) && seen.add(p.mounted) : true)) {
      const name = d.system ? { "/": apart ? "System" : "System and your data", "/srv/data": "Your data" }[p.mounted] || p.mounted : p.label || p.name, folder = p.mounted?.match(/^\/srv\/data\/voidcloud\/files\/([^/]+)$/)?.[1];
      if (p.used != null) lines.push(room(folder ? el("a", { href: "#/files/shared/" + encodeURIComponent(folder), textContent: name }) : name, `${bytes(p.used)} of ${bytes(p.space)}`, meter(p.used / p.space, name)));
      else lines.push(line(null, name, `${bytes(p.size)}${p.type ? "" : ", not formatted"}`, !d.system && !p.mounted && p.type && button("Open", job(d, "open/" + p.name), "main")));
    }
    if (s.testing != null) lines.push(room("Self-test", `${100 - s.testing}% done`, meter(1 - s.testing / 100, "Self-test")));
    if (failing || bad) lines.push(el("p", { className: "sline bad", textContent: failing ? "This drive is failing. Copy your files off it now." : `${bad} damaged sectors. Keep a backup of this drive.` }));
    if (/fail|error/i.test((s.tests?.[0]?.result || "").replace(/without error/i, ""))) lines.push(el("p", { className: "sline bad", textContent: `Last test: ${s.tests[0].result.toLowerCase()}.` }));
    if (s.updated) lines.push(el("p", { className: "sline dim small", textContent: `${s.temperature != null ? `${s.temperature} °C${s.temperature >= 50 ? ", too warm" : ""}. ` : ""}Switched on for ${(s.hours / 8766).toFixed(1)} years. Checked ${ago(s.updated)}.` }));
    return sheet(...lines);
  }
  // The drive only reports how far a self-test is when asked, so ask now and then.
  ctx.every(20000, async () => { for (const d of JSON.parse(last)) if (d.smart.testing != null) await api("POST", `/disks/${d.name}/health`); });
  ctx.every(8000, load); await load(); await analyser(usage, ctx);
}
