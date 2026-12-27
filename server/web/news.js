// What is new in VoidCloud, and the notice that the box got a new version while this page was open.
import { el, popup, button } from "/ui.js";
export function showNews(r) {
  const close = popup("What's new", el("div", { className: "gap news" }, ...r.news.map((v, i) => el("section", { className: "gap" }, el("h3", { textContent: `${v.version}: ${v.title}` }), el("ul", { className: "points" }, ...v.points.map(p => el("li", { textContent: p }))))))); close.box.classList.add("small-popup"); localStorage.news = r.version;
}
const mine = new URL(import.meta.url).searchParams.get("v"); let shown = false;
// Asks whether the box still has the page you are looking at. Never reloads by itself: you may be writing something.
export async function stale() {
  if (shown || !mine || document.hidden) return; let now; try { now = await (await fetch("/health", { cache: "no-store" })).json(); } catch { return; }
  if (!now.page || now.page === mine || shown) return; shown = true;
  document.body.append(el("div", { id: "fresh", role: "status" }, el("span", { textContent: "VoidCloud was updated" }), button("Reload the page", () => location.reload(), "main"), button("Later", () => document.getElementById("fresh").remove())));
}
