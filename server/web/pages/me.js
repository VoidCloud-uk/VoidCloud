import { drive } from "/extras.js";
import { qr } from "/qr.js";
import { session, api, el, head, section, act, ask, note, button, popup, copyText, ago, brief, detail } from "/ui.js";

// Pictures instead of a list, so you see what you get.
function choose(label, key, options, dots) {
  const box = el("div", { className: "looks", role: "radiogroup", ariaLabel: label }), draw = () => box.replaceChildren(...Object.entries(options).map(([value, text]) => { const b = el("button", { type: "button", className: "look" + (dots ? " dot" : ""), role: "radio", title: text, ariaLabel: text, ariaChecked: (localStorage[key] || Object.keys(options)[0]) === value }, el("i", { className: `${key}-${value}` }), dots ? "" : text); b.onclick = () => { localStorage[key] = value; applyTheme(); dispatchEvent(new Event("look")); draw(); }; return b; })); draw(); return row(label, "", box);
}

const send = (m, p, d) => api(m, p, JSON.stringify(d)), line = (label, input) => el("label", { className: "field" }, label, input);
const secret = () => el("input", { type: "password", required: !session.key, autocomplete: "current-password" }), small = close => { close.box.classList.add("small-popup"); return close; };
const once = (title, words, text, more = []) => { const close = popup(title, el("div", { className: "stack" }, el("p", { textContent: words }), el("pre", { className: "secret", textContent: text }), el("div", { className: "row" }, button("Copy", () => copyText(text), "main"), ...more))); return small(close); };

// Two-step login: scan, type the code, keep the spare codes.
async function twoOn(redraw) {
  const { secret: key, link } = await api("POST", "/me/two/start"), pass = secret(), code = el("input", { required: true, inputMode: "numeric", autocomplete: "one-time-code", maxLength: 7, placeholder: "123456" }), go = el("button", { className: "main", textContent: "Turn it on" });
  const form = el("form", { className: "stack" }, el("p", { textContent: "Scan this with an authenticator app, such as Google Authenticator, Aegis or Apple Passwords." }), qr(link), el("a", { className: "button", href: link, textContent: "Open it on this phone" }), detail("Type it in instead", el("code", { className: "secret", textContent: key.match(/.{1,4}/g).join(" ") })), line("The code it shows now", code), !session.key && line("Your password", pass), go), close = small(popup("Two-step login", form));
  form.onsubmit = act(go, async () => { const { spare } = await send("POST", "/me/two", { on: true, code: code.value, password: pass.value }); close(); await redraw(); once("Keep these codes", "Each one gets you in once if you lose your phone. Print them, or put them in your password manager. They are not shown again.", spare.join("\n")); });
}
function confirm(title, words, label, run) {
  const pass = secret(), go = el("button", { className: "main", textContent: label }), form = el("form", { className: "stack" }, el("p", { textContent: words }), !session.key && line("Your password", pass), go), close = small(popup(title, form)); form.onsubmit = act(go, async () => { await run(pass.value); close(); });
}
function newKey(redraw) {
  const name = el("input", { required: true, maxLength: 40, placeholder: "My phone" }), pass = secret(), go = el("button", { className: "main", textContent: "Make it" }), form = el("form", { className: "stack" }, line("What is it for?", name), !session.key && line("Your password", pass), go), close = small(popup("New app password", form)); name.focus();
  form.onsubmit = act(go, async () => { const r = await send("POST", "/me/keys", { label: name.value, password: pass.value }); close(); await redraw(); once("Your app password", `Type this into the app, with the name ${r.name}. It is not shown again.`, r.password); });
}
// One line of a settings list: what it is, how it stands, and what you can do.
const row = (title, info, ...does) => el("div", { className: "setrow" }, el("div", { className: "grow" }, title, info && (typeof info === "string" ? brief(info) : info)), ...does.filter(Boolean));
const group = (title, ...rows) => el("section", { className: "panel setlist" }, el("h2", { textContent: title }), ...rows.filter(Boolean));
function newPassword() {
  const field = (label, autocomplete, minLength) => { const i = el("input", { type: "password", required: true, autocomplete, minLength }); return [line(label, i), i]; };
  const [a, old] = field("Current password", "current-password", 0), [b, fresh] = field("New password", "new-password", 8), [c, again] = field("New password again", "new-password", 8), go = el("button", { className: "main", textContent: "Change password" }), form = el("form", { className: "stack" }, a, b, c, go), close = small(popup("New password", form));
  if (session.key) { a.hidden = true; old.required = false; } (session.key ? fresh : old).focus();
  form.onsubmit = act(go, async () => { if (fresh.value !== again.value) throw Error("The new passwords don't match"); await send("POST", "/me/password", { old: old.value, new: fresh.value }); close(); note("Password changed. Other devices were logged out, and app passwords removed."); });
}
async function safety(box) {
  const redraw = () => safety(box), s = await api("GET", "/me/security"), left = s.devices.filter(d => !d.this).length, dav = `http://${location.host}/dav/`;
  box.replaceChildren(
    group("Logging in", row("Password", "", button("Change", newPassword)),
      row("Two-step login", s.two ? `On. ${s.spare} spare codes left.|To get new ones, turn it off and on again. The network drive can't ask for a code: there your password alone still works.` : "Off. A stolen password is enough to get in.|Turned on, VoidCloud also asks for a code from your phone. The network drive can't ask for one: there your password alone still works.", s.two ? button("Turn off", () => confirm("Turn it off?", "Your password alone is then enough to get in.", "Turn off", async password => { await send("POST", "/me/two", { on: false, password }); await redraw(); })) : button("Turn on", () => twoOn(redraw), "main"))),
    group("Apps on your phone", row("App passwords", "For calendars, books and photo backup.|They can't open VoidCloud itself. Changing your password removes them all.", button("New", () => newKey(redraw))),
      ...s.keys.map(k => row(k.label, k.used ? `Used ${ago(k.used)}` : "Not used yet", button("Remove", async () => { if (await ask(`Remove the password for "${k.label}"? That app stops working until it gets a new one.`, "Remove")) { await api("DELETE", "/me/keys/" + k.id); await redraw(); } }))),
      row("Sync address", el("span", { className: "brief dim small" }, el("code", { textContent: dav }), brief(" |For any app that speaks WebDAV, with an app password. On a phone, apps such as PhotoSync or FolderSync can back up photos to it by themselves: use a folder like mine/Photos. On a Mac: Finder, Go, Connect to Server. On Windows, the network drive works better. Works at home and through NetBird or Tailscale.")), button("Copy", () => copyText(dav)))),
    group("Where you are logged in", ...s.devices.map(d => row(d.device, d.this ? "This device" : [d.far ? "from the internet" : d.ip, ago(d.since)].filter(Boolean).join(", "), !d.this && button("Log out", async () => { await api("DELETE", "/me/devices/" + d.id); await redraw(); }))), left > 1 && el("div", { className: "row" }, button("Log out all others", async () => { if (await ask("Log out every other device?", "Log out")) { await api("DELETE", "/me/devices/others"); await redraw(); } }, "link")), !s.devices.length && el("p", { className: "dim", textContent: "Only by the box's own key." })));
}

export default async function (view, ctx) {
  view.append(head("My account"), el("p", { className: "dim", textContent: `${session.user}, ${session.admin ? "admin" : "member"}` }), ...(session.user ? [el("div", { className: "row" }, button("Log out", () => document.getElementById("logout").click()))] : []), group("Looks", choose("Theme", "theme", { dark: "Dark", light: "Light", device: "Automatic" }), choose("Colour", "accent", { amber: "Amber", blue: "Blue", green: "Green", pink: "Pink", violet: "Violet", teal: "Teal", red: "Red" }, true)));
  if (session.user) { const box = el("div"); view.append(box); await safety(box); }
  const net = el("div"), part = section("Network drive", net); part.hidden = true; view.append(part); part.hidden = !await drive(net);
}
