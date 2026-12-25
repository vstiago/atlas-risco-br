// @ts-check
/**
 * Gerenciador compartilhado de preferências de tema (claro/escuro/automático) e escala de fonte.
 */

/** @typedef {"auto" | "light" | "dark"} ThemeMode */
/** @typedef {"light" | "dark"} EffectiveTheme */
/** @typedef {"sm" | "md" | "lg" | "xl"} FontScale */
/** @typedef {{ mode: ThemeMode, resolved: EffectiveTheme }} ThemeState */

/**
 * @typedef {object} PrefsStorageLike
 * @property {(key: string) => string | null} getItem
 * @property {(key: string, value: string) => void} setItem
 * @property {(key: string) => void} removeItem
 */

/**
 * @typedef {object} PrefsWindowLike
 * @property {PrefsStorageLike | null} [localStorage]
 * @property {Document | null} [document]
 * @property {(query: string) => { matches: boolean, addEventListener?: (type: string, listener: EventListenerOrEventListenerObject) => void, removeEventListener?: (type: string, listener: EventListenerOrEventListenerObject) => void }} [matchMedia]
 * @property {(event: Event) => boolean} [dispatchEvent]
 * @property {typeof CustomEvent} [CustomEvent]
 * @property {(type: string, listener: (evt: Event) => void) => void} [addEventListener]
 * @property {(type: string, listener: (evt: Event) => void) => void} [removeEventListener]
 */

/**
 * @typedef {object} EcoPrefsOptions
 * @property {"tri" | "binary"} [cycle]
 * @property {string} [legacyThemeKey]
 * @property {string} [legacyFontKey]
 * @property {HTMLElement | null} [themeButton]
 * @property {HTMLElement | null} [fontDecBtn]
 * @property {HTMLElement | null} [fontResetBtn]
 * @property {HTMLElement | null} [fontIncBtn]
 * @property {((state: ThemeState) => void) | null} [onThemeChange]
 * @property {PrefsWindowLike | Window | null} [win]
 * @property {Document | null} [doc]
 */

/**
 * @typedef {object} EcoPrefsController
 * @property {() => ThemeMode} getThemeMode
 * @property {() => EffectiveTheme} getResolvedTheme
 * @property {(nextMode: ThemeMode | string, opts?: { persist?: boolean }) => ThemeState} setThemeMode
 * @property {() => ThemeState} cycleTheme
 * @property {() => FontScale} getFontScale
 * @property {(nextScale: FontScale | string, opts?: { persist?: boolean }) => FontScale} setFontScale
 * @property {(delta: number) => FontScale} stepFontScale
 * @property {() => void} syncFromStorage
 * @property {() => void} destroy
 */

export const ECO_THEME_KEY = "ecobr:theme";
export const ECO_FONT_KEY = "ecobr:font";
/** @type {readonly FontScale[]} */
export const FONT_SCALES = ["sm", "md", "lg", "xl"];
export const THEME_EVENT = "ecobr:theme-change";

/** @type {Set<string>} */
const THEME_MODES = new Set(["auto", "light", "dark"]);
/** @type {Set<string>} */
const FONT_SCALE_SET = new Set(FONT_SCALES);

/**
 * @param {string | null | undefined} raw
 * @returns {string}
 */
function cleanStored(raw) {
  return String(raw ?? "").trim().replace(/^["']+|["']+$/g, "");
}

/**
 * @param {PrefsWindowLike | Window | null | undefined} win
 * @returns {PrefsWindowLike | null}
 */
function getWindow(win) {
  if (win) return /** @type {PrefsWindowLike} */ (win);
  return typeof window !== "undefined" ? window : null;
}

/**
 * @param {Document | null | undefined} doc
 * @param {PrefsWindowLike | Window | null | undefined} win
 * @returns {Document | null}
 */
function getDocument(doc, win) {
  if (doc) return doc;
  const w = getWindow(win);
  if (w?.document) return w.document;
  return typeof document !== "undefined" ? document : null;
}

/**
 * @param {PrefsWindowLike | null} w
 * @param {string} key
 * @returns {string}
 */
function safeReadStorage(w, key) {
  if (!w?.localStorage || !key) return "";
  try {
    return cleanStored(w.localStorage.getItem(key));
  } catch {
    return "";
  }
}

/**
 * @param {PrefsWindowLike | null} w
 * @param {string} key
 * @param {string} value
 * @returns {void}
 */
function safeWriteStorage(w, key, value) {
  if (!w?.localStorage || !key) return;
  try {
    w.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota or private mode restrictions.
  }
}

/**
 * @param {PrefsWindowLike | null} w
 * @param {string} key
 * @returns {void}
 */
function safeRemoveStorage(w, key) {
  if (!w?.localStorage || !key) return;
  try {
    w.localStorage.removeItem(key);
  } catch {
    // Ignore restricted storage errors.
  }
}

/**
 * @param {{ win?: PrefsWindowLike | Window | null, legacyThemeKey?: string }} [options]
 * @returns {ThemeMode}
 */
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

/**
 * @param {ThemeMode | string} [mode="auto"]
 * @param {PrefsWindowLike | Window | null} [win=null]
 * @returns {EffectiveTheme}
 */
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

/**
 * @param {ThemeMode | string} [mode="auto"]
 * @param {{ doc?: Document | null, win?: PrefsWindowLike | Window | null, themeButton?: HTMLElement | null, onThemeChange?: ((state: ThemeState) => void) | null }} [options]
 * @returns {ThemeState}
 */
export function applyThemeMode(mode = "auto", { doc = null, win = null, themeButton = null, onThemeChange = null } = {}) {
  const normalized = /** @type {ThemeMode} */ (THEME_MODES.has(mode) ? mode : "auto");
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
    /** @type {Record<ThemeMode, string>} */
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

/**
 * @param {{ win?: PrefsWindowLike | Window | null, legacyFontKey?: string }} [options]
 * @returns {FontScale}
 */
export function getStoredFontScale({ win = null, legacyFontKey = "" } = {}) {
  const w = getWindow(win);
  const direct = safeReadStorage(w, ECO_FONT_KEY);
  if (FONT_SCALE_SET.has(direct)) return /** @type {FontScale} */ (direct);
  if (legacyFontKey) {
    const legacy = safeReadStorage(w, legacyFontKey);
    if (FONT_SCALE_SET.has(legacy)) return /** @type {FontScale} */ (legacy);
  }
  return "md";
}

/**
 * @param {FontScale | string} [scale="md"]
 * @param {{ doc?: Document | null, win?: PrefsWindowLike | Window | null, fontDecBtn?: HTMLElement | null, fontResetBtn?: HTMLElement | null, fontIncBtn?: HTMLElement | null }} [options]
 * @returns {FontScale}
 */
export function applyFontScale(
  scale = "md",
  { doc = null, win = null, fontDecBtn = null, fontResetBtn = null, fontIncBtn = null } = {},
) {
  const normalized = /** @type {FontScale} */ (FONT_SCALE_SET.has(scale) ? scale : "md");
  const w = getWindow(win);
  const d = getDocument(doc, w);
  const root = d?.documentElement;
  if (root) {
    root.dataset.fontScale = normalized;
  }

  const idx = FONT_SCALES.indexOf(normalized);
  if (fontDecBtn) {
    /** @type {HTMLElement & { disabled?: boolean }} */ (fontDecBtn).disabled = idx <= 0;
  }
  if (fontIncBtn) {
    /** @type {HTMLElement & { disabled?: boolean }} */ (fontIncBtn).disabled =
      idx >= FONT_SCALES.length - 1;
  }
  if (fontResetBtn) {
    const isDefault = normalized === "md";
    fontResetBtn.classList?.toggle("is-active", isDefault);
    fontResetBtn.setAttribute?.("aria-pressed", String(isDefault));
  }
  return normalized;
}

/**
 * @param {EcoPrefsOptions} [options]
 * @returns {EcoPrefsController}
 */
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

  /**
   * @param {ThemeMode | string} nextMode
   * @param {{ persist?: boolean }} [opts]
   * @returns {ThemeState}
   */
  const setThemeMode = (nextMode, { persist = true } = {}) => {
    currentTheme = /** @type {ThemeMode} */ (THEME_MODES.has(nextMode) ? nextMode : "auto");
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

  /**
   * @param {FontScale | string} nextScale
   * @param {{ persist?: boolean }} [opts]
   * @returns {FontScale}
   */
  const setFontScale = (nextScale, { persist = true } = {}) => {
    currentFont = /** @type {FontScale} */ (FONT_SCALE_SET.has(nextScale) ? nextScale : "md");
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
    /** @type {ThemeMode[]} */
    const order = osPrefersDark ? ["auto", "light", "dark"] : ["auto", "dark", "light"];
    const idx = order.indexOf(currentTheme);
    const next = order[(idx + 1) % order.length];
    return setThemeMode(next);
  };

  /**
   * @param {number} delta
   * @returns {FontScale}
   */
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
  /** @param {Event} evt */
  const onStorage = (evt) => {
    const k = /** @type {StorageEvent} */ (evt)?.key ?? null;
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
