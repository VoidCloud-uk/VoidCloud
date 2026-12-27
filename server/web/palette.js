// Quick search: Ctrl+K or Cmd+K. Jumps to pages, apps and common actions.
import { session, api, el, toHash } from "/ui.js";
import { icon } from "/icons.js";
import { kindOf, where } from "/player.js";
const ACTIONS = [["Add an app", "apps/+library"], ["Set up a network drive for Windows or Mac", "apps/+extra/netdrive"], ["Set up torrents", "apps/+extra/torrents"], ["Set up TV streaming", "apps/+extra/tv"], ["Write code", "apps/+new"], ["Upload an app", "apps/+upload"], ["Add a person", "people"], ["Check for Debian updates", "system"], ["Restart or shut down", "system"], ["Check drive health", "disks"]];
let open = false;
export async function palette(modules) {
  if (open || document.querySelector("dialog[open]")) return; open = true;
  const input = el("input", { placeholder: "Search files, apps and settings", ariaLabel: "Search", role: "combobox", autocomplete: "off", spellcheck: false }), list = el("div", { role: "listbox", ariaLabel: "Results" }), box = el("dialog", { id: "palette" }, input, list);
  let all = [...modules.map(m => [m.title, m.id, m.id]), ["Shared files", "files/shared", "files"], ["Trash", "files/trash", "files"], ...(session.admin ? ACTIONS.map(([t, to]) => [t, to, "go"]) : []), ["Change colours", "me", "go"], ["Change your password", "me", "go"]], hits = [], at = 0, files = [], timer, turn = 0;
  // Files are looked up on the box while you type.
  const lookup = () => { clearTimeout(timer); const text = input.value.trim(), mine = ++turn; if (text.length < 2) { files = []; return; } timer = setTimeout(async () => {
    const found = await Promise.all([...(session.user && !session.key ? ["mine"] : []), "shared"].map(async p => { try { return (await api("GET", "/files/search?" + new URLSearchParams({ path: p, q: text }))).entries.slice(0, 6).map(f => ({ ...f, path: [p, f.inside, f.name].filter(Boolean).join("/") })); } catch { return []; } })); if (mine !== turn || !open) return;
    files = found.flat().slice(0, 7).map(f => { const up = f.path.split("/").slice(0, -1).join("/"), to = p => "files/" + p.split("/").map(toHash).join("/"); return [f.name, to(f.folder ? f.path : up), f.folder ? "files" : { photos: "photo", video: "media", music: "music" }[kindOf(f.name)] || "notes", "", f.folder ? "" : f.name, where({ path: f.path, folder: f.inside })]; }); draw();
  }, 220); };
  const go = h => { if (!h) return; if (h[3]) sessionStorage.find = h[3]; if (h[4]) sessionStorage.open = h[4]; box.close(); if (location.hash === "#/" + h[1]) dispatchEvent(new Event("hashchange")); else location.hash = "#/" + h[1]; };
  const draw = () => {
    const words = input.value.toLowerCase().split(/\s+/).filter(Boolean); hits = all.filter(a => words.every(w => a[0].toLowerCase().includes(w))).slice(0, files.length ? 5 : 8); if (words.length) hits.push(...files); if (words.length) hits.push([`Search my files for "${input.value.trim()}"`, "files/mine", "files", input.value.trim()]); at = Math.min(at, hits.length - 1);
    list.replaceChildren(...hits.map((h, i) => { const o = el("div", { role: "option", id: "hit" + i, ariaSelected: String(i === at) }, icon(h[2]), el("span", { textContent: h[0] }), h[5] && el("small", { className: "dim", textContent: h[5] })); o.onclick = () => go(h); o.onpointermove = () => { if (at !== i) { at = i; draw(); } }; return o; })); input.setAttribute("aria-activedescendant", "hit" + at);
  };
  input.oninput = () => { at = 0; draw(); lookup(); }; input.onkeydown = e => { const d = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); at = (at + d + hits.length) % hits.length; draw(); } else if (e.key === "Enter") { e.preventDefault(); go(hits[at]); } };
  box.onclick = e => { if (e.target === box) box.close(); }; box.onclose = () => { open = false; box.remove(); };
  document.body.append(box); box.showModal(); draw();
  try { const [mine, every] = await Promise.all([api("GET", "/launcher"), session.admin ? api("GET", "/apps") : { apps: [] }]); all = [...mine.apps.map(a => [a.title || a.name, `apps/${a.name}/open`, a.library || "apps"]), ...all, ...every.apps.map(a => [`Settings of ${a.title || a.name}`, "apps/" + a.name, a.library || "apps"])]; draw(); } catch {}
}
