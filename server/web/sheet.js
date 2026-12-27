// The lists on the pages under Manage the box: one box, with a line for each thing. What it is on the left, what you can do on the right.
import { el } from "/ui.js";
import { icon } from "/icons.js";
export const sheet = (...lines) => el("div", { className: "slab" }, el("div", {}, ...lines));
// Two sheets side by side when there is room: halves([left, ...], [right, ...])
export const halves = (...sides) => el("div", { className: "halves" }, ...sides.map(s => el("div", {}, ...s)));
// picture: the name of an icon, a node or nothing. acts: buttons.
export const line = (picture, title, sub, ...acts) => {
  const all = acts.filter(Boolean), name = el("strong"), what = el("div", { className: "what" }, name); name.append(...[title].flat()); if (sub) what.append(sub instanceof Node ? sub : el("span", { className: "dim small", textContent: sub }));
  return el("div", { className: "sline" }, picture && (picture instanceof Node ? picture : el("span", { className: "appicon" }, icon(picture))), what, all.length > 0 && el("div", { className: "acts" }, ...all));
};
// The same for a page with mixed things in it: every kid gets a line of its own.
export const boxed = (title, ...kids) => { const s = sheet(...kids.filter(Boolean)); s.classList.add("loose"); return el("section", {}, title && el("h2", { textContent: title }), s); };
export const badge = (text, how = "") => el("span", { className: "badge " + how, textContent: text });
// Room on a drive: the name and the numbers above a bar as wide as the box.
export const room = (name, text, bar) => el("div", { className: "sroom" }, el("span", {}, name), el("span", { className: "dim small", textContent: text }), bar);
