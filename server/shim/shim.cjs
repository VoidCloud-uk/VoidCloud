// The same as sitecustomize.py, for Node.js.
const mine = Number(process.env.PORT); let free = true;
if (process.env.VOIDCLOUD_SHIM && mine) {
  const net = require("net"), plain = net.Server.prototype.listen;
  net.Server.prototype.listen = function (...a) {
    const o = a[0], asked = o && typeof o === "object" ? o.port : /^\d+$/.test(String(o)) ? o : undefined;
    if (free && Number(asked) > 0) { free = false; if (Number(asked) !== mine) { console.error(`This app asked for port ${asked}. VoidCloud connects it for you, so its page opens as usual.`); a[0] = typeof o === "object" ? { ...o, port: mine } : mine; } }
    return plain.apply(this, a);
  };
}
