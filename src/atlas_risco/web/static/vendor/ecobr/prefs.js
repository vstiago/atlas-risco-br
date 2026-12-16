/**
 * Gerenciador compartilhado de preferências de tema (claro/escuro/automático) e escala de fonte.
 */

export const ECO_THEME_KEY = "ecobr:theme";
export const ECO_FONT_KEY = "ecobr:font";
export const FONT_SCALES = ["sm", "md", "lg", "xl"];
export const THEME_EVENT = "ecobr:theme-change";

const THEME_MODES = new Set(["auto", "light", "dark"]);
const FONT_SCALE_SET = new Set(FONT_SCALES);

function cleanStored(raw) {
  return String(raw ?? "").trim().replace(/^["']+|["']+$/g, "");
}

function getWindow(win) {
  if (win) return win;
  return typeof window !== "undefined" ? window : null;
}

function getDocument(doc, win) {
  if (doc) return doc;
  const w = getWindow(win);
  if (w?.document) return w.document;
  return typeof document !== "undefined" ? document : null;
}

function safeReadStorage(w, key) {
  if (!w?.localStorage || !key) return "";
  try {
    return cleanStored(w.localStorage.getItem(key));
  } catch {
    return "";
  }
}

function safeWriteStorage(w, key, value) {
  if (!w?.localStorage || !key) return;
  try {
    w.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota or private mode restrictions.
  }
}

function safeRemoveStorage(w, key) {
  if (!w?.localStorage || !key) return;
  try {
    w.localStorage.removeItem(key);
  } catch {
    // Ignore restricted storage errors.
  }
}

export function getStoredTheme({ win = null, legacyThemeKey = "" } = {}) {
  const w = getWindow(win);
  const direct = safeReadStorage(w, ECO_THEME_KEY);
  if (direct === "light" || direct === "dark") return direct;
  if (legacyThemeKey) {
    const legacy = safeReadStorage(w, legacyThemeKey);
    if (legacy === "light" || legacy === "dark") return legacy;
  }
  return "auto";
}

export function resolveEffectiveTheme(mode = "auto", win = null) {
  if (mode === "light" || mode === "dark") return mode;
  const w = getWindow(win);
  try {
    if (w && typeof w.matchMedia === "function" && w.matchMedia("(prefers-color-scheme: dark)").matches) {
      return "dark";
    }
  } catch {
    // Ignore matchMedia unavailability.
  }
  return "light";
}

export function applyThemeMode(mode = "auto", { doc = null, win = null, themeButton = null, onThemeChange = null } = {}) {
  const normalized = THEME_MODES.has(mode) ? mode : "auto";
  const w = getWindow(win);
  const d = getDocument(doc, w);
  const root = d?.documentElement;

  if (root) {
    if (normalized === "light" || normalized === "dark") {
      root.setAttribute("data-theme", normalized);
    } else if (typeof root.removeAttribute === "function") {
      root.removeAttribute("data-theme");
    }
  }

  const resolved = resolveEffectiveTheme(normalized, w);
  if (themeButton) {
    const labelMap = {
      auto: "Tema: Auto",
      dark: "Tema: Escuro",
      light: "Tema: Claro",
    };
    themeButton.textContent = labelMap[normalized];
    if (typeof themeButton.setAttribute === "function") {
      themeButton.setAttribute("aria-pressed", String(resolved === "dark"));
      themeButton.setAttribute("data-theme-mode", normalized);
    }
  }

  if (typeof onThemeChange === "function") {
    onThemeChange({ mode: normalized, resolved });
  }
  if (w && typeof w.dispatchEvent === "function" && typeof w.CustomEvent === "function") {
    try {
      w.dispatchEvent(new w.CustomEvent(THEME_EVENT, { detail: { mode: normalized, resolved } }));
    } catch {
      // Ignore environments with custom non-constructible CustomEvent mocks.
    }
  }
  return { mode: normalized, resolved };
}

export function getStoredFontScale({ win = null, legacyFontKey = "" } = {}) {
  const w = getWindow(win);
  const direct = safeReadStorage(w, ECO_FONT_KEY);
  if (FONT_SCALE_SET.has(direct)) return direct;
  if (legacyFontKey) {
    const legacy = safeReadStorage(w, legacyFontKey);
    if (FONT_SCALE_SET.has(legacy)) return legacy;
  }
  return "md";
}

export function applyFontScale(
  scale = "md",
  { doc = null, win = null, fontDecBtn = null, fontResetBtn = null, fontIncBtn = null } = {},
) {
  const normalized = FONT_SCALE_SET.has(scale) ? scale : "md";
  const w = getWindow(win);
  const d = getDocument(doc, w);
  const root = d?.documentElement;
  if (root) {
    root.dataset.fontScale = normalized;
  }

  const idx = FONT_SCALES.indexOf(normalized);
  if (fontDecBtn) {
    fontDecBtn.disabled = idx <= 0;
  }
  if (fontIncBtn) {
    fontIncBtn.disabled = idx >= FONT_SCALES.length - 1;
  }
  if (fontResetBtn) {
    const isDefault = normalized === "md";
    fontResetBtn.classList?.toggle("is-active", isDefault);
    fontResetBtn.setAttribute?.("aria-pressed", String(isDefault));
  }
  return normalized;
}

export function initEcoPrefs({
  cycle = "tri",
  legacyThemeKey = "",
  legacyFontKey = "",
  themeButton = null,
  fontDecBtn = null,
  fontResetBtn = null,
  fontIncBtn = null,
  onThemeChange = null,
  win = null,
  doc = null,
} = {}) {
  const w = getWindow(win);
  const d = getDocument(doc, w);

  let currentTheme = getStoredTheme({ win: w, legacyThemeKey });
  let currentFont = getStoredFontScale({ win: w, legacyFontKey });

  const renderTheme = () =>
    applyThemeMode(currentTheme, { doc: d, win: w, themeButton, onThemeChange });

  const renderFont = () =>
    applyFontScale(currentFont, { doc: d, win: w, fontDecBtn, fontResetBtn, fontIncBtn });

  const setThemeMode = (nextMode, { persist = true } = {}) => {
    currentTheme = THEME_MODES.has(nextMode) ? nextMode : "auto";
    if (persist) {
      if (currentTheme === "light" || currentTheme === "dark") {
        safeWriteStorage(w, ECO_THEME_KEY, currentTheme);
      } else {
        safeRemoveStorage(w, ECO_THEME_KEY);
      }
      if (legacyThemeKey) {
        safeRemoveStorage(w, legacyThemeKey);
      }
    }
    return renderTheme();
  };

  const setFontScale = (nextScale, { persist = true } = {}) => {
    currentFont = FONT_SCALE_SET.has(nextScale) ? nextScale : "md";
    if (persist) {
      if (currentFont === "md") {
        safeRemoveStorage(w, ECO_FONT_KEY);
      } else {
        safeWriteStorage(w, ECO_FONT_KEY, currentFont);
      }
      if (legacyFontKey) {
        safeRemoveStorage(w, legacyFontKey);
      }
    }
    return renderFont();
  };

  const cycleTheme = () => {
    if (cycle === "binary") {
      const resolved = resolveEffectiveTheme(currentTheme, w);
      return setThemeMode(resolved === "dark" ? "light" : "dark");
    }
    const osPrefersDark = resolveEffectiveTheme("auto", w) === "dark";
    const order = osPrefersDark ? ["auto", "light", "dark"] : ["auto", "dark", "light"];
    const idx = order.indexOf(currentTheme);
    const next = order[(idx + 1) % order.length];
    return setThemeMode(next);
  };

  const stepFontScale = (delta) => {
    const idx = FONT_SCALES.indexOf(currentFont);
    const nextIdx = Math.max(0, Math.min(FONT_SCALES.length - 1, idx + delta));
    return setFontScale(FONT_SCALES[nextIdx]);
  };

  const syncFromStorage = () => {
    currentTheme = getStoredTheme({ win: w, legacyThemeKey });
    currentFont = getStoredFontScale({ win: w, legacyFontKey });
    renderTheme();
    renderFont();
  };

  const onThemeClick = () => {
    cycleTheme();
  };
  const onDecClick = () => {
    stepFontScale(-1);
  };
  const onResetClick = () => {
    setFontScale("md");
  };
  const onIncClick = () => {
    stepFontScale(1);
  };
  const onStorage = (evt) => {
    const k = evt?.key ?? null;
    if (
      k === null ||
      k === ECO_THEME_KEY ||
      k === ECO_FONT_KEY ||
      (legacyThemeKey && k === legacyThemeKey) ||
      (legacyFontKey && k === legacyFontKey)
    ) {
      syncFromStorage();
    }
  };
  const onPageShow = () => {
    syncFromStorage();
  };
  const onMediaChange = () => {
    if (currentTheme === "auto") {
      renderTheme();
    }
  };

  themeButton?.addEventListener("click", onThemeClick);
  fontDecBtn?.addEventListener("click", onDecClick);
  fontResetBtn?.addEventListener("click", onResetClick);
  fontIncBtn?.addEventListener("click", onIncClick);
  w?.addEventListener?.("storage", onStorage);
  w?.addEventListener?.("pageshow", onPageShow);

  const mql =
    w && typeof w.matchMedia === "function" ? w.matchMedia("(prefers-color-scheme: dark)") : null;
  mql?.addEventListener?.("change", onMediaChange);

  renderTheme();
  renderFont();

  return {
    getThemeMode: () => currentTheme,
    getResolvedTheme: () => resolveEffectiveTheme(currentTheme, w),
    setThemeMode,
    cycleTheme,
    getFontScale: () => currentFont,
    setFontScale,
    stepFontScale,
    syncFromStorage,
    destroy() {
      themeButton?.removeEventListener?.("click", onThemeClick);
      fontDecBtn?.removeEventListener?.("click", onDecClick);
      fontResetBtn?.removeEventListener?.("click", onResetClick);
      fontIncBtn?.removeEventListener?.("click", onIncClick);
      w?.removeEventListener?.("storage", onStorage);
      w?.removeEventListener?.("pageshow", onPageShow);
      mql?.removeEventListener?.("change", onMediaChange);
    },
  };
}
