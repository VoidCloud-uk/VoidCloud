import { act, api, el, head, note, section } from "/ui.js";

export default async function (view, ctx) {
  const text = el("textarea", { ariaLabel: "Notes", value: (await api("GET", "/notes")).text }), save = el("button", { className: "main", textContent: "Save" });
  save.onclick = act(save, async () => { await api("PUT", "/notes", JSON.stringify({ text: text.value })); note("Saved"); });
  view.append(head(ctx.title), section("", text, save));
}
