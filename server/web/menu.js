// A small menu, next to a button or where the mouse is. On a phone it comes up from the bottom of the screen.
import { el, act } from "/ui.js";
import { icon } from "/icons.js";
// items: { text, icon, run, href, danger, hint }, or null for a line between two groups. at: a mouse event or a button.
export function menu(at, items, title) {
  const from = document.activeElement, box = el("div", { className: "menu", role: "menu", ariaLabel: title || "Menu" }), shade = el("div", { className: "menushade" }, box);
  const close = () => { shade.remove(); removeEventListener("hashchange", close); removeEventListener("resize", close); from?.isConnected && from.focus({ preventScroll: true }); };
  if (title) box.append(el("div", { className: "menutitle", textContent: title }));
  for (const i of items.filter((x, n, all) => x !== false && x !== undefined && !(x === null && (n === 0 || all[n - 1] === null)))) {
    if (!i) { box.append(el("hr")); continue; }
    const b = el(i.href ? "a" : "button", { ...(i.href ? { href: i.href, ...(i.outside ? { target: "_blank", rel: "noreferrer" } : {}) } : { type: "button" }), className: i.danger ? "danger" : "" }, icon(i.icon || "circle"), el("span", { className: "grow", textContent: i.text }), i.hint && el("kbd", { textContent: i.hint })); b.setAttribute("role", "menuitem"); b.tabIndex = -1;
    b.onclick = e => { close(); if (i.run) act(null, i.run)(e); }; box.append(b);
  }
  shade.onpointerdown = e => { if (e.target === shade) { e.preventDefault(); close(); } }; shade.oncontextmenu = e => { e.preventDefault(); if (e.target === shade) close(); };
  box.onkeydown = e => {
    const all = [...box.querySelectorAll("[role=menuitem]")], n = all.indexOf(document.activeElement); e.stopPropagation();
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); close(); } else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); all[(n + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus(); } else if (e.key === "Home" || e.key === "End") { e.preventDefault(); all.at(e.key === "Home" ? 0 : -1).focus(); }
    else if (e.key.length === 1 && e.key !== " ") all.find((x, k) => k > n && x.textContent.toLowerCase().startsWith(e.key.toLowerCase()))?.focus();
  };
  (document.fullscreenElement || [...document.querySelectorAll("dialog[open]")].at(-1) || document.body).append(shade);
  const r = at.currentTarget || at instanceof Element ? (at.currentTarget || at).getBoundingClientRect() : null, mouse = at.type === "contextmenu" && (at.clientX || at.clientY), W = innerWidth, H = innerHeight, w = box.offsetWidth, h = box.offsetHeight;
  if (W > 720) { const x = mouse ? at.clientX : r.right - w, y = mouse ? at.clientY : r.bottom + 4; box.style.left = Math.max(8, Math.min(x, W - w - 8)) + "px"; box.style.top = Math.max(8, y + h > H - 8 ? (mouse ? y - h : r.top - h - 4) : y) + "px"; }
  addEventListener("hashchange", close); addEventListener("resize", close); box.querySelector("[role=menuitem]")?.focus({ preventScroll: true }); return close;
}
// The three dots.
export const dots = (label, items) => { const b = el("button", { type: "button", className: "ib dots", ariaLabel: label, title: "More" }, icon("more")); b.setAttribute("aria-haspopup", "menu"); b.onclick = e => { e.preventDefault(); e.stopPropagation(); menu(b, items(), innerWidth <= 720 ? label.replace(/^Actions for /, "") : ""); }; return b; };
