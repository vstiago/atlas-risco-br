/**
 * Inicialização síncrona (sem FOUC) do tema e escala de fonte do Ecossistema Aberto BR.
 * Uso no <head>: <script src="./vendor/ecobr/theme-init.js"></script>
 */
(function () {
  var root = document.documentElement;
  if (!root) return;

  function cleanValue(raw) {
    return String(raw || "").trim().replace(/^["']+|["']+$/g, "");
  }

  function readStorage(key) {
    if (!key) return "";
    try {
      return cleanValue(window.localStorage.getItem(key));
    } catch (_) {
      return "";
    }
  }

  var ds = document.currentScript && document.currentScript.dataset ? document.currentScript.dataset : {};
  var theme = readStorage("ecobr:theme") || readStorage(ds.legacyThemeKey);
  if (theme === "light" || theme === "dark") {
    root.setAttribute("data-theme", theme);
  }

  var font = readStorage("ecobr:font") || readStorage(ds.legacyFontKey);
  if (font === "sm" || font === "md" || font === "lg" || font === "xl") {
    root.dataset.fontScale = font;
  }
})();
