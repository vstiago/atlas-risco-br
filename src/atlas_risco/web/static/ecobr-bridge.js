// @ts-check
/* Bridge ES module connecting classic app.js to vendored ecobr-kit tier1 primitives */

import { containsPiiInInput } from "./vendor/ecobr/pii-guard.js";
import { applyThemeMode, getStoredTheme, initEcoPrefs } from "./vendor/ecobr/prefs.js";
import { createQrSvgElement } from "./vendor/ecobr/qrcode.js";
import {
  copyTextToClipboard,
  populatePrintDossier,
  renderShareQrInto,
} from "./vendor/ecobr/report-core.js";
import {
  buildSafeCardPayload,
  CARD_PALETTES,
  downloadResultCardPng,
} from "./vendor/ecobr/share-card.js";

const bridge = Object.freeze({
  CARD_PALETTES,
  applyThemeMode,
  buildSafeCardPayload,
  containsPiiInInput,
  copyTextToClipboard,
  createQrSvgElement,
  downloadResultCardPng,
  getStoredTheme,
  initEcoPrefs,
  populatePrintDossier,
  renderShareQrInto,
});

window.AtlasEcoBr = bridge;
window.dispatchEvent(new CustomEvent("atlas:ecobr-ready", { detail: bridge }));
