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
 * @typedef {object} IcsAlarmInput
 * @property {string} trigger
 * @property {string} description
 * @property {string} [action]
 */

/**
 * @typedef {object} IcsEventInput
 * @property {string} uid
 * @property {string} dateCompact
 * @property {string} [dateEndCompact]
 * @property {string} summary
 * @property {string} [description]
 * @property {string} [dtStamp]
 * @property {string} [rrule]
 * @property {string | string[]} [categories] Categorias (string separada por vírgula ou array `string[]`).
 * @property {string} [status]
 * @property {IcsAlarmInput[]} [alarms]
 * @property {string[]} [extraLines] Linhas RFC 5545 confiáveis já formatadas (ex.: `URL:...`).
 */

/**
 * Normaliza espaços em branco e remove bordas.
 * @param {unknown} text
 * @returns {string}
 */
export function cleanText(text) {
  return String(text ?? "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Quebra texto em até `maxLines` linhas respeitando `maxWidth` em contexto Canvas 2D.
 * @param {{ measureText: (text: string) => { width: number } }} ctx
 * @param {unknown} text
 * @param {number} maxWidth
 * @param {number} maxLines
 * @returns {string[]}
 */
export function wrapCanvasText(ctx, text, maxWidth, maxLines) {
  const limitLines = Math.floor(Number(maxLines));
  if (!ctx || !Number.isFinite(limitLines) || limitLines <= 0) return [];
  const words = cleanText(text).split(" ").filter(Boolean);
  if (words.length === 0) return [];
  /** @type {string[]} */
  const lines = [];
  let idx = 0;
  while (idx < words.length && lines.length < limitLines) {
    let cur = words[idx];
    idx += 1;
    while (idx < words.length) {
      const cand = `${cur} ${words[idx]}`;
      if (ctx.measureText(cand).width <= maxWidth) {
        cur = cand;
        idx += 1;
      } else {
        break;
      }
    }
    lines.push(cur);
  }
  if (idx < words.length && lines.length > 0) {
    let last = `${lines[lines.length - 1]}...`;
    while (ctx.measureText(last).width > maxWidth && last.includes(" ")) {
      last = `${last.slice(0, last.lastIndexOf(" ")).replace(/[.,;:]+$/, "")}...`;
    }
    lines[lines.length - 1] = last;
  }
  return lines;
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
 * @param {{ ignoreSelector?: string, ignoreContainerSelector?: string, maxParams?: number }} [options]
 * @returns {ReportParamItem[]}
 */
export function collectPanelParameters(
  panelEl,
  {
    ignoreSelector = '[data-no-persist="true"], [data-report-ignore="true"]',
    ignoreContainerSelector = "[data-report-toolbar]",
    maxParams = Infinity,
  } = {},
) {
  if (!panelEl || typeof panelEl.querySelectorAll !== "function") return [];
  /** @type {ReportParamItem[]} */
  const items = [];
  /** @type {Set<string>} */
  const seenLabels = new Set();
  for (const node of panelEl.querySelectorAll("input, select, textarea")) {
    if (items.length >= maxParams) break;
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
 * @param {{ ignoreContainerSelector?: string, maxLines?: number, skipBoilerplate?: boolean, includeHeader?: boolean, titleSelector?: string, legalSelector?: string }} [options]
 * @returns {string[]}
 */
export function extractResultLines(
  resultEl,
  {
    ignoreContainerSelector = "[data-report-toolbar]",
    maxLines = 28,
    skipBoilerplate = false,
    includeHeader = true,
    titleSelector = "",
    legalSelector = "",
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

  if (titleSelector && typeof resultEl.querySelector === "function") {
    const titleNode = resultEl.querySelector(titleSelector);
    if (titleNode && !(ignoreContainerSelector && titleNode.closest?.(ignoreContainerSelector))) {
      push(titleNode.textContent);
    }
  }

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
  if (legalSelector && lines.length < maxLines && typeof resultEl.querySelector === "function") {
    const legalNode = resultEl.querySelector(legalSelector);
    if (legalNode && !(ignoreContainerSelector && legalNode.closest?.(ignoreContainerSelector))) {
      push(legalNode.textContent);
    }
  }
  if (lines.length === 0) {
    const fallback = cleanText(resultEl.textContent);
    if (fallback) push(fallback);
  }
  return lines;
}

/**
 * @param {{ appName?: string, title?: string, competencia?: string, paramsLines?: Array<{ label?: string, value?: unknown }>, resultLines?: string[], legalNotice?: string, maxParams?: number, maxResults?: number }} [options]
 * @returns {string}
 */
export function buildPlainTextSummary({
  appName = "Ecossistema Aberto BR",
  title = "",
  competencia = "",
  paramsLines = [],
  resultLines = [],
  legalNotice = "",
  maxParams = 20,
  maxResults = 22,
} = {}) {
  /** @type {string[]} */
  const parts = [];
  parts.push(`=== ${cleanText(title) || cleanText(appName)} ===`);
  if (competencia) parts.push(`Referência normativa: ${cleanText(competencia)}`);
  parts.push("Privacidade: simulação calculada no seu aparelho, sem envio de CPF ou dados pessoais.");
  parts.push("");

  if (Array.isArray(paramsLines) && paramsLines.length > 0) {
    parts.push("Dados informados:");
    for (const p of paramsLines.slice(0, maxParams)) {
      if (p?.label && p?.value !== undefined) {
        parts.push(`- ${cleanText(p.label)}: ${cleanText(p.value)}`);
      }
    }
    parts.push("");
  }

  if (Array.isArray(resultLines) && resultLines.length > 0) {
    parts.push("Resultado calculado:");
    for (const line of resultLines.slice(0, maxResults)) {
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

const _icsUtf8Encoder = new TextEncoder();

/**
 * Remove quebras de linha para evitar injeção CRLF em propriedades ICS de linha única.
 * @param {unknown} raw
 * @returns {string}
 */
function sanitizeSingleLine(raw) {
  return String(raw ?? "").replace(/[\r\n]+/g, "").trim();
}

/**
 * Dobra uma linha única RFC 5545 pelo limite em octetos UTF-8 sem partir code points.
 * Pré-condição: `line` não deve conter `\r`/`\n` (use `sanitizeSingleLine` ou `escapeIcsText` antes).
 * Recomenda-se `maxOctets >= 5` para acomodar code points UTF-8 de 4 bytes + espaço de continuação;
 * o piso estrito em runtime permanece `>= 2`.
 * @param {unknown} line
 * @param {number} [maxOctets]
 * @returns {string}
 */
export function foldIcsLine(line, maxOctets = 75) {
  const limitMax = Math.floor(Number(maxOctets));
  if (!Number.isFinite(limitMax) || limitMax < 2) {
    throw new RangeError("maxOctets deve ser um número >= 2.");
  }
  const text = String(line ?? "").replace(/[\r\n]+/g, "");
  /** @type {string[]} */
  const chunks = [];
  let current = "";
  let currentBytes = 0;
  let limit = limitMax;
  for (const ch of text) {
    const chBytes = _icsUtf8Encoder.encode(ch).length;
    if (current && currentBytes + chBytes > limit) {
      chunks.push(current);
      current = ch;
      currentBytes = chBytes;
      limit = limitMax - 1;
    } else {
      current += ch;
      currentBytes += chBytes;
    }
  }
  if (current) chunks.push(current);
  return chunks.join("\r\n ");
}

/**
 * @param {unknown} raw
 * @param {{ escapeNewlines?: boolean }} [options]
 * @returns {string}
 */
export function escapeIcsText(raw, { escapeNewlines = true } = {}) {
  const normalized = String(raw ?? "").replace(/\\/g, "\\\\");
  const withNewlines = escapeNewlines
    ? normalized.replace(/\r?\n|\r/g, "\\n")
    : normalized.replace(/\r?\n|\r/g, " ");
  return withNewlines.replace(/,/g, "\\,").replace(/;/g, "\\;");
}

/**
 * @param {{ prodId?: string, calName?: string | null, includeMethod?: boolean, foldLines?: boolean, escapeNewlines?: boolean, events?: IcsEventInput[], dtStamp?: string }} [options]
 * @returns {string}
 */
export function buildIcsCalendar({
  prodId = "-//Ecossistema Aberto BR//Agenda Offline//PT",
  calName = "Agenda Cívica",
  includeMethod = true,
  foldLines = false,
  escapeNewlines = true,
  events = [],
  dtStamp = "20261215T000000Z",
} = {}) {
  /** @param {unknown} raw */
  const esc = (raw) => escapeIcsText(raw, { escapeNewlines });
  const cleanDefaultDtStamp = sanitizeSingleLine(dtStamp);
  const cleanCalName = calName !== null && calName !== undefined ? sanitizeSingleLine(calName) : "";
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    `PRODID:${esc(prodId)}`,
    "CALSCALE:GREGORIAN",
  ];
  if (includeMethod) {
    lines.push("METHOD:PUBLISH");
  }
  if (cleanCalName !== "") {
    lines.push(`X-WR-CALNAME:${esc(cleanCalName)}`);
  }

  for (const ev of events) {
    const cleanDate = sanitizeSingleLine(ev?.dateCompact);
    if (!ev?.uid || !cleanDate || !ev?.summary) continue;
    const cleanEvDtStamp = ev.dtStamp ? sanitizeSingleLine(ev.dtStamp) : "";
    lines.push("BEGIN:VEVENT");
    lines.push(`UID:${esc(ev.uid)}`);
    lines.push(`DTSTAMP:${cleanEvDtStamp || cleanDefaultDtStamp}`);
    lines.push(`DTSTART;VALUE=DATE:${cleanDate}`);
    if (ev.dateEndCompact) {
      const cleanDateEnd = sanitizeSingleLine(ev.dateEndCompact);
      if (cleanDateEnd) lines.push(`DTEND;VALUE=DATE:${cleanDateEnd}`);
    }
    if (ev.rrule) {
      const cleanRrule = sanitizeSingleLine(ev.rrule);
      if (cleanRrule) lines.push(`RRULE:${cleanRrule}`);
    }
    lines.push(`SUMMARY:${esc(ev.summary)}`);
    if (ev.description) {
      lines.push(`DESCRIPTION:${esc(ev.description)}`);
    }
    if (ev.categories !== undefined && ev.categories !== null) {
      const rawItems = Array.isArray(ev.categories)
        ? ev.categories
        : String(ev.categories).split(",");
      const formattedCategories = rawItems
        .map((item) => String(item ?? "").trim())
        .filter(Boolean)
        .map((item) => esc(item));
      if (formattedCategories.length > 0) {
        lines.push(`CATEGORIES:${formattedCategories.join(",")}`);
      }
    }
    if (ev.status) {
      const cleanStatus = sanitizeSingleLine(ev.status);
      if (cleanStatus) lines.push(`STATUS:${cleanStatus}`);
    }
    if (Array.isArray(ev.extraLines)) {
      for (const extra of ev.extraLines) {
        const cleanExtra = sanitizeSingleLine(extra);
        if (cleanExtra) lines.push(cleanExtra);
      }
    }
    if (Array.isArray(ev.alarms)) {
      for (const alarm of ev.alarms) {
        const cleanTrigger = sanitizeSingleLine(alarm?.trigger);
        if (!cleanTrigger || !sanitizeSingleLine(alarm?.description)) continue;
        const cleanAction = sanitizeSingleLine(alarm?.action) || "DISPLAY";
        lines.push("BEGIN:VALARM");
        lines.push(`TRIGGER:${cleanTrigger}`);
        lines.push(`ACTION:${cleanAction}`);
        lines.push(`DESCRIPTION:${esc(alarm.description)}`);
        lines.push("END:VALARM");
      }
    }
    lines.push("END:VEVENT");
  }

  lines.push("END:VCALENDAR");
  const outputLines = foldLines ? lines.map((line) => foldIcsLine(line)) : lines;
  return `${outputLines.join("\r\n")}\r\n`;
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
