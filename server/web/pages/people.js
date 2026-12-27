import { api, el, head, button, ask, act, note, date, popup } from "/ui.js";

export default async function (view, ctx) {
  const list = el("div", { className: "cards people" });
  const add = () => {
    const name = el("input", { required: true, autocapitalize: "none", autocomplete: "off", pattern: "[a-z][a-z0-9\\-]{1,31}", title: "2 to 32 of a-z, 0-9 and -, starting with a letter" }), pass = el("input", { type: "password", required: true, minLength: 8, autocomplete: "new-password" }), admin = el("input", { type: "checkbox" }), go = el("button", { className: "main", textContent: "Add person" });
    const form = el("form", { className: "stack" }, el("label", { className: "field" }, "Name", name), el("label", { className: "field" }, "Password, at least 8 characters", pass), el("label", { className: "check" }, admin, "Admin: may also manage apps, disks, people and the box itself"), go), close = popup("Add a person", form); close.box.classList.add("small-popup");
    form.onsubmit = act(go, async () => { const { added } = await api("POST", "/people", JSON.stringify({ name: name.value, password: pass.value, admin: admin.checked })); close(); await load(); note(`${added} can log in now`); }); name.focus();
  };
  view.append(head("People", button("Add a person", add, "main")), el("p", { className: "dim lede", textContent: "One login for this page, the apps and the network drive." }), el("section", {}, list),
    el("p", { className: "dim small after", textContent: "Everyone gets private files and can use the shared ones. An admin with access to the box itself can read all of them." }));
  const change = p => [
    button("New password", async () => { const password = await ask(`New password for ${p.name} (at least 8 characters). This logs them out everywhere.`, "Set password", "", "password"); if (password) { await api("POST", `/people/${p.name}/password`, JSON.stringify({ password })); note("Password changed"); } }),
    button(p.admin ? "Remove admin" : "Make admin", async () => { if (!p.admin && !await ask(`Make ${p.name} an admin? They will control apps, disks, people and power.`, "Make admin")) return; await api("POST", `/people/${p.name}/admin`, JSON.stringify({ admin: !p.admin })); await load(); }),
    p.two && button("Lost phone", async () => { if (await ask(`Turn off two-step login for ${p.name}? Their password alone is then enough. Do this only if you are sure it is really them asking.`, "Turn off")) { await api("DELETE", `/people/${p.name}/two`); await load(); } }),
    button("Remove", async () => { if (await ask(`Remove ${p.name} and erase their private files, trash and Mac backup? This can't be undone.`, "Remove person")) { await api("DELETE", "/people/" + p.name); await load(); note(`Removed ${p.name}`); } })].filter(Boolean);
  async function load() {
    const { people } = await api("GET", "/people");
    list.replaceChildren(...people.map(p => el("div", { className: "card" }, el("div", { className: "cardhead" }, el("span", { className: "appicon face", textContent: p.name[0].toUpperCase() }), el("span", {}, el("strong", { textContent: p.name + (p.you ? " (you)" : "") }), el("div", { className: "dim small", textContent: `${p.admin ? "Admin" : "Member"}, added ${date(p.created)}${p.two ? ", two-step login" : ""}` }))),
      el("div", { className: "row" }, ...(p.you ? [el("a", { className: "button", href: "#/me", textContent: "My account" })] : change(p))))));
  }
  await load();
}
