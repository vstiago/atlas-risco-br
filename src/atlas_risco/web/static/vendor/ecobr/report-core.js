// @ts-check
/**
 * Utilitários compartilhados de relatório: captura de parâmetros, resumo em texto,
 * QR Code de compartilhamento, dossiê A4, barra de ações, calendário .ics e clipboard.
 */

import { createQrSvgElement } from "./qrcode.js";

/**
 * @typedef {object} ReportParamItem
 * @property {string} id
 * @property {string} label
 * @property {string} value
 */

/**
 * @typedef {object} ReportToolbarButton
 * @property {string} label
 * @property {string} [id]
 * @property {string} [className]
 * @property {((ev: MouseEvent) => void) | null} [onClick]
 */

/**
 * @typedef {object} IcsEventInput
 * @property {string} uid
 * @property {string} dateCompact
 * @property {string} [dateEndCompact]
 * @property {string} summary
 * @property {string} [description]
 * @property {string} [dtStamp]
 */

/**
 * @param {unknown} text
 * @returns {string}
 */
function cleanText(text) {
  return String(text ?? "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * @param {HTMLElement} el
 * @param {HTMLElement} panelEl
 * @returns {boolean}
 */
function isHiddenInPanel(el, panelEl) {
  /** @type {HTMLElement | null} */
  let cur = el;
  while (cur && cur !== panelEl) {
    if (cur.hidden || cur.getAttribute?.("aria-hidden") === "true") return true;
    if (cur.style && cur.style.display === "none") return true;
    cur = cur.parentElement;
  }
  return false;
}

/**
 * @param {HTMLElement | null} control
 * @param {HTMLElement | null} panelEl
 * @returns {string}
 */
function resolveFieldLabel(control, panelEl) {
  if (!control) return "";
  if (control.id && panelEl && typeof panelEl.querySelector === "function") {
    const lbl = panelEl.querySelector(`label[for="${control.id}"]`);
    if (lbl) {
      const txt = cleanText(lbl.textContent);
      if (txt) return txt;
    }
  }
  const parentLabel = control.closest?.("label");
  if (parentLabel) {
    const txt = cleanText(parentLabel.textContent);
    if (txt) return txt;
  }
  return cleanText(control.getAttribute?.("aria-label") || control.id || "");
}

/**
 * @param {HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement | null} control
 * @returns {string}
 */
function readControlDisplay(control) {
  if (!control) return "";
  if (control.type === "checkbox") {
    return /** @type {HTMLInputElement} */ (control).checked ? "Sim" : "Não";
  }
  if (control.tagName === "SELECT") {
    const selectEl = /** @type {HTMLSelectElement} */ (control);
    const opt = selectEl.selectedOptions?.[0];
    return cleanText(opt ? opt.textContent : selectEl.value);
  }
  const raw = cleanText(control.value);
  if (!raw) return "";
  return raw.length > 90 ? `${raw.slice(0, 87)}...` : raw;
}

/**
 * @param {HTMLElement | null | undefined} panelEl
 * @param {{ ignoreSelector?: string, ignoreContainerSelector?: string }} [options]
 * @returns {ReportParamItem[]}
 */
export function collectPanelParameters(
  panelEl,
  {
    ignoreSelector = '[data-no-persist="true"], [data-report-ignore="true"]',
    ignoreContainerSelector = "[data-report-toolbar]",
  } = {},
) {
  if (!panelEl || typeof panelEl.querySelectorAll !== "function") return [];
  /** @type {ReportParamItem[]} */
  const items = [];
  /** @type {Set<string>} */
  const seenLabels = new Set();
  for (const node of panelEl.querySelectorAll("input, select, textarea")) {
    const ctrl = /** @type {HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement} */ (node);
    if (ctrl.disabled || ctrl.type === "button" || ctrl.type === "submit") continue;
    if (typeof ctrl.matches === "function" && ignoreSelector && ctrl.matches(ignoreSelector)) {
      continue;
    }
    if (
      ctrl.getAttribute?.("data-no-persist") === "true" ||
      ctrl.dataset?.noPersist === "true" ||
      ctrl.getAttribute?.("data-report-ignore") === "true"
    ) {
      continue;
    }
    if (ignoreContainerSelector && ctrl.closest?.(ignoreContainerSelector)) continue;
    if (isHiddenInPanel(ctrl, panelEl)) continue;

    const label = resolveFieldLabel(ctrl, panelEl);
    if (!label) continue;
    const value = readControlDisplay(ctrl);
    if (value === "") continue;

    const dedupKey = `${label}::${value}`;
    if (seenLabels.has(dedupKey)) continue;
    seenLabels.add(dedupKey);
    items.push({ id: ctrl.id || "", label, value });
  }
  return items;
}

const BOILERPLATE_LINE_RE =
  /^(?:Privacidade:\s*Sem cadastro|Exibidas:\s*\d+|Censo INEP:\s*\d+|Edições válidas:\s*\d+|Modalidades avaliadas:\s*\S+|Pacotes locais:\s*\d+|Estratégia 1ª|use os botões)/i;

/**
 * @param {Element | null | undefined} node
 * @returns {string}
 */
function extractLabelValue(node) {
  if (!node || typeof node.querySelector !== "function") return "";
  const lbl = cleanText(
    node.querySelector(".kpi-label, .metric-label, [data-share-label]")?.textContent,
  );
  const val = cleanText(
    node.querySelector(".kpi-val, .kpi-value, .metric-val, .metric-value, [data-share-value]")
      ?.textContent,
  );
  if (lbl && val) {
    return `${lbl.replace(/:$/, "")}: ${val}`;
  }
  return "";
}

/**
 * @param {Element | null | undefined} node
 * @returns {string}
 */
function extractOfferLine(node) {
  if (!node || typeof node.querySelector !== "function") return "";
  const title = cleanText(
    node.querySelector("h3, h4, .offer-title, strong")?.textContent,
  );
  const meta = cleanText(node.querySelector(".offer-meta")?.textContent);
  /** @type {string[]} */
  const badges = [];
  if (typeof node.querySelectorAll === "function") {
    for (const b of node.querySelectorAll(".badge")) {
      const t = cleanText(b.textContent);
      if (t && badges.length < 2) badges.push(t);
    }
  }
  const head = [title, meta].filter(Boolean).join(" — ");
  if (head) {
    return badges.length > 0 ? `${head} (${badges.join(" · ")})` : head;
  }
  return cleanText(node.textContent);
}

/**
 * @param {Element | null | undefined} resultEl
 * @param {{ ignoreContainerSelector?: string, maxLines?: number, skipBoilerplate?: boolean, includeHeader?: boolean }} [options]
 * @returns {string[]}
 */
export function extractResultLines(
  resultEl,
  {
    ignoreContainerSelector = "[data-report-toolbar]",
    maxLines = 28,
    skipBoilerplate = false,
    includeHeader = true,
  } = {},
) {
  if (!resultEl) return [];
  /** @type {string[]} */
  const lines = [];
  /** @type {Set<string>} */
  const seen = new Set();
  /** @param {unknown} raw */
  const push = (raw) => {
    const txt = cleanText(raw);
    if (!txt || txt.length < 3 || seen.has(txt)) return;
    if (skipBoilerplate && BOILERPLATE_LINE_RE.test(txt)) return;
    seen.add(txt);
    lines.push(txt);
  };

  const blocks = resultEl.querySelectorAll
    ? resultEl.querySelectorAll(
        "[data-share-highlight], h3, h4, p, .metric-card, .metric-box, .kpi-box, .offer-card, .offer-item, .alert-box, li",
      )
    : [];
  for (const node of blocks) {
    if (ignoreContainerSelector && node.closest?.(ignoreContainerSelector)) continue;
    if (node.getAttribute?.("data-share-skip") === "true" || node.closest?.('[data-share-skip="true"]')) {
      continue;
    }
    if (!includeHeader && node.closest?.(".sheet-header")) continue;
    if (node.closest?.("details:not([open])")) continue;

    // Avoid duplicating child nodes inside already structured containers
    const tag = String(node.tagName || "").toUpperCase();
    const isSubNode =
      (tag === "H3" || tag === "H4" || tag === "P" || tag === "LI") &&
      node.closest?.(".offer-item, .offer-card, .kpi-box, .metric-box, .metric-card");
    if (isSubNode) continue;

    const lv = extractLabelValue(node);
    if (lv) {
      push(lv);
    } else if (node.classList?.contains?.("offer-item") || node.classList?.contains?.("offer-card")) {
      push(extractOfferLine(node));
    } else {
      push(node.textContent);
    }
    if (lines.length >= maxLines) break;
  }
  if (lines.length === 0) {
    const fallback = cleanText(resultEl.textContent);
    if (fallback) push(fallback);
  }
  return lines;
}

/**
 * @param {{ appName?: string, title?: string, competencia?: string, paramsLines?: Array<{ label?: string, value?: unknown }>, resultLines?: string[], legalNotice?: string }} [options]
 * @returns {string}
 */
export function buildPlainTextSummary({
  appName = "Ecossistema Aberto BR",
  title = "",
  competencia = "",
  paramsLines = [],
  resultLines = [],
  legalNotice = "",
} = {}) {
  /** @type {string[]} */
  const parts = [];
  parts.push(`=== ${cleanText(title) || cleanText(appName)} ===`);
  if (competencia) parts.push(`Referência normativa: ${cleanText(competencia)}`);
  parts.push("Privacidade: simulação calculada no seu aparelho, sem envio de CPF ou dados pessoais.");
  parts.push("");

  if (Array.isArray(paramsLines) && paramsLines.length > 0) {
    parts.push("Dados informados:");
    for (const p of paramsLines.slice(0, 20)) {
      if (p?.label && p?.value !== undefined) {
        parts.push(`- ${cleanText(p.label)}: ${cleanText(p.value)}`);
      }
    }
    parts.push("");
  }

  if (Array.isArray(resultLines) && resultLines.length > 0) {
    parts.push("Resultado calculado:");
    for (const line of resultLines.slice(0, 22)) {
      parts.push(`• ${cleanText(line)}`);
    }
    parts.push("");
  }

  if (legalNotice) {
    parts.push(`Aviso: ${cleanText(legalNotice)}`);
  }
  return parts.join("\n").trim();
}

/**
 * @param {HTMLElement | null | undefined} containerEl
 * @param {string} shareUrl
 * @param {{ size?: number, label?: string, darkColor?: string, lightColor?: string, doc?: Document | null }} [options]
 * @returns {boolean}
 */
export function renderShareQrInto(
  containerEl,
  shareUrl,
  { size = 148, label = "QR Code do link da simulação", darkColor = "#182430", lightColor = "#ffffff", doc = null } = {},
) {
  if (!containerEl) return false;
  const d = doc || containerEl.ownerDocument || (typeof document !== "undefined" ? document : null);
  if (!d) return false;
  containerEl.innerHTML = "";
  try {
    const svg = createQrSvgElement(d, String(shareUrl || ""), {
      size,
      label,
      darkColor,
      lightColor,
    });
    containerEl.appendChild(svg);
    return true;
  } catch {
    const fallback = d.createElement("p");
    fallback.className = "muted";
    fallback.textContent = "Link muito longo para QR Code; use o botão de copiar link.";
    containerEl.appendChild(fallback);
    return false;
  }
}

/**
 * @param {{ headerEl?: HTMLElement | null, footerEl?: HTMLElement | null, appName?: string, title?: string, category?: string, competencia?: string, paramsLines?: Array<{ label?: string, value?: unknown }>, paramsSummary?: string, shareUrl?: string, includeQr?: boolean, legalNotice?: string, generatedAtLabel?: string, darkColor?: string, doc?: Document | null }} [options]
 * @returns {void}
 */
export function populatePrintDossier({
  headerEl = null,
  footerEl = null,
  appName = "Ecossistema Aberto BR",
  title = "",
  category = "",
  competencia = "",
  paramsLines = [],
  paramsSummary = "",
  shareUrl = "",
  includeQr = true,
  legalNotice = "",
  generatedAtLabel = "",
  darkColor = "#182430",
  doc = null,
} = {}) {
  const d =
    doc ||
    headerEl?.ownerDocument ||
    footerEl?.ownerDocument ||
    (typeof document !== "undefined" ? document : null);
  if (!d) return;

  if (headerEl) {
    headerEl.innerHTML = "";
    const meta = d.createElement("div");
    meta.className = "print-dossier-meta";
    const strong = d.createElement("strong");
    strong.textContent = [appName, category, title].filter(Boolean).join(" · ");
    meta.appendChild(strong);

    const sub = d.createElement("p");
    sub.textContent = [
      competencia ? `Referência: ${competencia}` : "",
      generatedAtLabel ? `Emitido em ${generatedAtLabel}` : "",
    ]
      .filter(Boolean)
      .join(" | ");
    meta.appendChild(sub);

    const summaryText =
      paramsSummary ||
      (Array.isArray(paramsLines)
        ? paramsLines.map((p) => `${cleanText(p.label)}: ${cleanText(p.value)}`).join(" | ")
        : "");
    if (summaryText) {
      const pEl = d.createElement("p");
      pEl.textContent = `Parâmetros: ${summaryText}`;
      meta.appendChild(pEl);
    }
    headerEl.appendChild(meta);
  }

  if (footerEl) {
    footerEl.innerHTML = "";
    if (legalNotice) {
      const pNotice = d.createElement("p");
      pNotice.textContent = cleanText(legalNotice);
      footerEl.appendChild(pNotice);
    }
    if (includeQr && shareUrl) {
      const qrBox = d.createElement("div");
      qrBox.className = "print-dossier-qr";
      renderShareQrInto(qrBox, shareUrl, { size: 112, darkColor, doc: d });
      footerEl.appendChild(qrBox);
    }
  }
}

/**
 * @param {HTMLElement | null | undefined} hostEl
 * @param {{ buttons?: ReportToolbarButton[], toolbarAttr?: string, doc?: Document | null }} [options]
 * @returns {HTMLDivElement | null}
 */
export function mountReportToolbar(
  hostEl,
  { buttons = [], toolbarAttr = "data-report-toolbar", doc = null } = {},
) {
  if (!hostEl) return null;
  const d = doc || hostEl.ownerDocument || (typeof document !== "undefined" ? document : null);
  if (!d) return null;

  const existing = hostEl.querySelector?.(`[${toolbarAttr}]`);
  if (existing) existing.remove?.();

  const bar = d.createElement("div");
  bar.className = "report-toolbar no-print";
  bar.setAttribute(toolbarAttr, "true");

  for (const spec of buttons) {
    if (!spec?.label) continue;
    const btn = d.createElement("button");
    btn.type = "button";
    btn.className = spec.className || "eco-util-btn";
    if (spec.id) btn.id = spec.id;
    btn.textContent = spec.label;
    if (typeof spec.onClick === "function") {
      btn.addEventListener("click", spec.onClick);
    }
    bar.appendChild(btn);
  }

  hostEl.prepend?.(bar);
  return bar;
}

/**
 * @param {unknown} raw
 * @returns {string}
 */
export function escapeIcsText(raw) {
  return String(raw ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/\r?\n/g, "\\n")
    .replace(/,/g, "\\,")
    .replace(/;/g, "\\;");
}

/**
 * @param {{ prodId?: string, calName?: string, events?: IcsEventInput[], dtStamp?: string }} [options]
 * @returns {string}
 */
export function buildIcsCalendar({
  prodId = "-//Ecossistema Aberto BR//Agenda Offline//PT",
  calName = "Agenda Cívica",
  events = [],
  dtStamp = "20261215T000000Z",
} = {}) {
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    `PRODID:${escapeIcsText(prodId)}`,
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    `X-WR-CALNAME:${escapeIcsText(calName)}`,
  ];

  for (const ev of events) {
    if (!ev?.uid || !ev?.dateCompact || !ev?.summary) continue;
    lines.push("BEGIN:VEVENT");
    lines.push(`UID:${escapeIcsText(ev.uid)}`);
    lines.push(`DTSTAMP:${ev.dtStamp || dtStamp}`);
    lines.push(`DTSTART;VALUE=DATE:${ev.dateCompact}`);
    if (ev.dateEndCompact) {
      lines.push(`DTEND;VALUE=DATE:${ev.dateEndCompact}`);
    }
    lines.push(`SUMMARY:${escapeIcsText(ev.summary)}`);
    if (ev.description) {
      lines.push(`DESCRIPTION:${escapeIcsText(ev.description)}`);
    }
    lines.push("END:VEVENT");
  }

  lines.push("END:VCALENDAR");
  return `${lines.join("\r\n")}\r\n`;
}

/**
 * @param {string} filename
 * @param {string} icsContent
 * @param {{ doc?: Document | null }} [options]
 * @returns {boolean}
 */
export function triggerIcsDownload(filename, icsContent, { doc = null } = {}) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  if (!d) return false;
  const blob = new Blob([String(icsContent || "")], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = d.createElement("a");
  link.href = url;
  link.download = filename || "agenda.ics";
  d.body?.appendChild?.(link);
  link.click?.();
  link.remove?.();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return true;
}

/**
 * @param {unknown} text
 * @param {{ nav?: Navigator | null, doc?: Document | null }} [options]
 * @returns {Promise<boolean>}
 */
export async function copyTextToClipboard(text, { nav = null, doc = null } = {}) {
  const value = String(text ?? "");
  const n = nav || (typeof navigator !== "undefined" ? navigator : null);
  if (n?.clipboard && typeof n.clipboard.writeText === "function") {
    try {
      await n.clipboard.writeText(value);
      return true;
    } catch {
      // Fall through to execCommand fallback.
    }
  }
  const d = doc || (typeof document !== "undefined" ? document : null);
  if (!d?.createElement || !d?.body) return false;
  const ta = d.createElement("textarea");
  ta.value = value;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  d.body.appendChild(ta);
  ta.select?.();
  let ok = false;
  try {
    ok = Boolean(d.execCommand?.("copy"));
  } catch {
    ok = false;
  }
  ta.remove?.();
  return ok;
}
