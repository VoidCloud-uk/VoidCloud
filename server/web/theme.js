// Runs before the page is drawn, so it never flashes the wrong colours.
(() => {
  const light = matchMedia("(prefers-color-scheme: light)");
  window.applyTheme = () => { const t = localStorage.theme || "dark", d = document.documentElement.dataset; d.theme = t === "device" ? light.matches ? "light" : "dark" : t; d.accent = localStorage.accent || "amber"; };
  applyTheme(); light.addEventListener("change", applyTheme);
})();
