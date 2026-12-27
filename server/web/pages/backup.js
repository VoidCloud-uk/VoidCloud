import { api, q, el, head, section, item, num, button, act, ask, note, bytes, ago, meter, empty, live, detail, work, panel, toggle } from "/ui.js";
import { icon } from "/icons.js";
import { press } from "/player.js";

const WORDS = { backup: ["Backup finished", "Backup stopped", "The backup failed"], restore: ["Your files are back", "Stopped", "Putting files back failed"] };

export default async function (view, ctx) {
  const now = el("div"), drives = el("div", { className: "gap" }), way = el("section", { hidden: true }), kept = el("div"), nightly = el("div"); let was = "", again = false, looking = "", night;
  const load = async () => { const r = await live("/backup", draw); again = r.job.state === "running"; return r; };
  const open = d => work("Opening the drive", async () => { await api("POST", `/disks/${d.disk}/open/${d.part}`); await load(); await settings(); });
  const start = d => async () => { await api("POST", "/backup/start", JSON.stringify({ folder: d.folder })); await load(); };
  const bring = async (d, what) => { await api("POST", "/backup/restore", JSON.stringify({ folder: d.folder, ...what })); await load(); scrollTo({ top: 0, behavior: "smooth" }); };

  // Looking inside the backup, folder by folder.
  async function look(d, path = "") {
    const r = await api("GET", "/backup/look" + q({ folder: d.folder, path })); if (!ctx.alive()) return; looking = d.folder; way.hidden = false; way.look = () => look(d, path).catch(() => {});
    const parts = path ? path.split("/") : [], crumb = (t, p, end) => end ? el("strong", { textContent: t }) : button(t, () => look(d, p), "link"), names = { shared: "Shared", mine: "My files" };
    const all = async () => { if (await ask("Put back everything that is missing on the box? For everyone, and apps that are gone too. Files that are on the box now stay as they are, but ones you deleted on purpose come back as well.", "Put it back")) await bring(d, { all: true }); };
    way.replaceChildren(el("div", { className: "head" }, el("h2", { textContent: "Get files back" }), button("Put all back", all), press("close", "Close", () => { way.hidden = true; looking = ""; })),
      el("div", { className: "row" }, crumb(d.name, "", !path), ...parts.flatMap((p, i) => [el("span", { className: "dim", textContent: "/" }), crumb(i ? p : names[p], parts.slice(0, i + 1).join("/"), i === parts.length - 1)])),
      ...r.entries.map(e => {
        const at = path ? path + "/" + e.name : e.name, name = el("span", { className: "row" }, icon(e.dir ? "files" : "doc"), e.dir ? button(e.title || e.name, () => look(d, at), "link") : e.name);
        return item(name, el("span", { className: "small " + (e.here ? "dim" : "bad"), textContent: !path ? "" : !e.here ? "Missing on the box" : e.same ? "" : "Changed since" }), !e.dir && num(bytes(e.size)), path && !(e.same && !e.dir) && button("Put back", () => bring(d, { paths: [at] }))); }),
      r.entries.length ? "" : empty("Nothing in here."), r.more ? empty(`And ${r.more.toLocaleString()} more. Put the whole folder back to get them.`) : "");
  }

  function draw(r) {
    const j = r.job, busy = j.state === "running", [done, stopped, failed] = WORDS[j.what] || WORDS.backup, back = j.what === "restore";
    if (night !== r.nightly) { night = r.nightly; nightly.replaceChildren(toggle("Back up every night", night, async on => { await api("POST", "/backup/nightly", JSON.stringify({ on })); night = on; }, "Between 2 and 6, while the drive is plugged in")); }
    now.hidden = j.state === "idle"; now.className = "panel gap";
    if (busy) { const known = j.text === "Copying" && j.size, m = meter(known ? j.done / j.size : 0, back ? "Putting files back" : "Backup"); if (!known) m.classList.add("moving"); now.replaceChildren(el("div", { className: "head" }, el("h2", { textContent: j.text }), button("Stop", async () => { await api("POST", "/backup/stop"); await load(); })), m, el("p", { className: "dim small", textContent: known ? `${bytes(j.done)} of ${bytes(j.size)}, ${j.copied.toLocaleString()} of ${j.files.toLocaleString()} files. You can leave this page.` : "You can leave this page." })); }
    else if (j.state !== "idle") now.replaceChildren(el("h2", { className: j.state === "failed" ? "bad" : "", textContent: j.state === "done" ? j.missed && !back ? "Backup finished, but some files are missing" : back && !j.copied ? "Nothing was missing" : done : j.state === "stopped" ? stopped : failed }),
      el("p", { textContent: j.state === "failed" ? `${j.error[0].toUpperCase() + j.error.slice(1)}. What was already copied stays.` : back ? [`${j.copied.toLocaleString()} ${j.copied === 1 ? "file" : "files"} put back, ${bytes(j.done)}.`, j.apps.length && `Apps: ${j.apps.join(", ")}.`, j.differs && `${j.differs.toLocaleString()} changed since the backup and stayed as they are. To get an older one, open its folder and press Put back.`].filter(Boolean).join(" ") : j.state === "stopped" ? `${j.copied.toLocaleString()} files were copied. The next backup carries on from there.` : j.copied ? `${j.copied.toLocaleString()} new or changed files were copied, ${bytes(j.done)}.` : "Everything was already up to date." }),
      ...(j.missed ? [detail(`${j.missed} not copied`, ...j.problems.map(p => item(p.name, el("span", { className: "dim small", textContent: p.why }))))] : []));
    if (was === "running" && !busy) { note(j.state === "done" ? done : j.state === "stopped" ? stopped : failed, j.state === "failed"); if (looking) way.look(); settings().catch(() => {}); } was = j.state;
    if (looking && !r.drives.some(d => d.folder === looking)) { way.hidden = true; looking = ""; }
    drives.replaceChildren(...r.drives.map(d => { const m = meter(d.used / d.space, d.name); m.classList.add("grow"); return el("div", { className: "panel gap" }, el("div", { className: "head" }, el("div", {}, el("h2", { textContent: d.name }), el("p", { className: "dim small", textContent: d.last ? `Last backup ${ago(d.last.time)}, ${d.last.files.toLocaleString()} files${d.last.missed ? `, ${d.last.missed} not copied` : ""}` : "No backup on this drive yet" })), !busy && el("div", { className: "row" }, button("Get files back", () => look(d)), button("Back up now", start(d), "main"))), el("div", { className: "row" }, m, num(`${bytes(d.space - d.used)} free`))); }),
      ...r.closed.map(d => el("div", { className: "panel head" }, el("div", {}, el("h2", { textContent: d.name }), el("p", { className: "dim small", textContent: `${bytes(d.size)}, plugged in but not open yet` })), button("Open", () => open(d), "main"))),
      ...(r.drives.length || r.closed.length ? [] : [el("div", { className: "panel gap" }, el("strong", { textContent: "Plug in a USB drive" }), el("p", { className: "dim", textContent: "It shows up here by itself. Nothing on it is erased." }))]));
  }

  // People, passwords and settings: a copy every day, on the box and on the drive.
  const when = t => new Date(t * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  async function settings() { showCopies(await api("GET", "/safety/copies")); }
  function showCopies(r) {
    const use = async c => {
      if (!await ask(`Go back to the people and settings of ${when(c.at)}? People added since then lose their account, and passwords are as they were. Files stay. Everyone has to log in again.`, "Go back")) return;
      await work("Putting people and settings back", async step => { await api("POST", "/safety/restore", JSON.stringify({ where: c.where, id: c.id })); step(null, "Starting again"); await new Promise(r => setTimeout(r, 9000)); const end = Date.now() + 180000; while (Date.now() < end) { try { const x = await fetch("/health", { cache: "no-store" }); if (x.ok) return location.reload(); } catch {} await new Promise(r => setTimeout(r, 2000)); } throw Error("VoidCloud has not come back yet. Wait a minute, then load this page again."); });
    };
    const line = c => item(el("span", {}, when(c.at), el("span", { className: "dim small", textContent: `  ${c.people.length} ${c.people.length === 1 ? "person" : "people"}${c.where === "box" ? "" : ", on the drive"}${c.id.endsWith("-before") ? ", before you went back" : ""}` })), button("Go back to this", () => use(c))), few = r.copies.slice(0, 3), more = r.copies.slice(3);
    kept.replaceChildren(panel("People and settings", el("div", { className: "row" }, el("span", { className: "dim small grow", textContent: "Copied every day when something changed, and with every backup." }), button("Copy now", async () => { showCopies(await api("POST", "/safety/copies")); note("People and settings are copied"); })), ...few.map(line), more.length ? detail(`${more.length} older`, ...more.map(line)) : ""));
  }
  view.append(head("Backup"), section("", now), section("", drives), way, section("", el("div", { className: "panel" }, nightly)), section("", kept),
    section("Good to know", detail("What is copied?", empty("Everyone's files, apps with what they saved, people and settings. Not the trash or Mac backups. The first time can take hours, later only changes are copied.")),
      detail("What if I delete or change a file?", empty("Deleted files stay on the backup drive. Changed files are replaced by the newer version.")),
      detail("The box is broken. Now what?", empty("Plug the drive into any computer: they are normal files. Or plug it into a new VoidCloud box, go back to your people and settings first, then get your files.")),
      detail("Who can see the backup?", empty("Anyone who has the drive, because it is not encrypted. Keep it somewhere safe."))));
  await Promise.all([load(), settings()]); ctx.every(1500, async () => { if (again) await load(); }); ctx.every(6000, async () => { if (!again) await load(); });
}
