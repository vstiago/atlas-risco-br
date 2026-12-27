// @ts-check
/**
 * Gerador offline de Cartão Visual PNG (1080×1080 ou 1200×630) com QR Code via Canvas 2D.
 * Funciona 100% no aparelho, sem cadastro, fontes externas ou envio a servidores.
 */

import { containsPiiInInput } from "./pii-guard.js";
import { encodeQrMatrix } from "./qrcode.js";

/**
 * @typedef {object} CardPalette
 * @property {string} appName
 * @property {string} accent
 * @property {string} accentSoft
 * @property {string} accentInk
 * @property {string} accentBorder
 * @property {string} defaultBaseUrl
 */

/**
 * @typedef {object} ShareCardInput
 * @property {string} [siteId]
 * @property {string} [appName]
 * @property {string} [slug]
 * @property {string} [title]
 * @property {string} [subtitle]
 * @property {string} [category]
 * @property {string} [competencia]
 * @property {readonly string[]} [highlights]
 * @property {string} [legalBasis]
 * @property {string} [shareUrl]
 * @property {string} [defaultBaseUrl]
 */

/**
 * @typedef {object} SafeCardPayload
 * @property {string} siteId
 * @property {string} appName
 * @property {string} slug
 * @property {string} title
 * @property {string} subtitle
 * @property {string} category
 * @property {string} competencia
 * @property {string[]} highlights
 * @property {string} legalBasis
 * @property {string} qrUrl
 * @property {string} routeLabel
 */

/**
 * @typedef {{ ok: true, payload: SafeCardPayload } | { ok: false, error: string }} SafeCardResult
 */

/** @type {Readonly<Record<string, CardPalette>>} */
export const CARD_PALETTES = Object.freeze({
  direitos: {
    appName: "direitos-br",
    accent: "#146341",
    accentSoft: "#EAF5EF",
    accentInk: "#103E29",
    accentBorder: "#C6E2D2",
    defaultBaseUrl: "https://vstiago.github.io/direitos-br/",
  },
  mei: {
    appName: "mei-br",
    accent: "#0F6B6E",
    accentSoft: "#E6F5F5",
    accentInk: "#094548",
    accentBorder: "#B3DEDF",
    defaultBaseUrl: "https://vstiago.github.io/mei-br/",
  },
  estudante: {
    appName: "estudante-br",
    accent: "#234FA8",
    accentSoft: "#EAF0FB",
    accentInk: "#15336E",
    accentBorder: "#C2D3F4",
    defaultBaseUrl: "https://vstiago.github.io/estudante-br/",
  },
  campo: {
    appName: "campo-br",
    accent: "#8A5A12",
    accentSoft: "#FBF3E4",
    accentInk: "#5C3B09",
    accentBorder: "#E5CFA6",
    defaultBaseUrl: "https://vstiago.github.io/campo-br/",
  },
  atlas: {
    appName: "atlas-risco-br",
    accent: "#156599",
    accentSoft: "#E9F3FA",
    accentInk: "#0D4266",
    accentBorder: "#B8D8EE",
    defaultBaseUrl: "https://vstiago.github.io/atlas-risco-br/",
  },
});

/**
 * @param {unknown} text
 * @param {number} [maxLen=104]
 * @returns {string}
 */
function cleanLine(text, maxLen = 104) {
  const normalized = String(text ?? "")
    .replace(/\s+/g, " ")
    .trim();
  if (!normalized) return "";
  return normalized.length > maxLen ? `${normalized.slice(0, maxLen - 3).trimEnd()}...` : normalized;
}

/**
 * @param {CanvasRenderingContext2D} ctx
 * @param {string} text
 * @param {number} maxWidth
 * @param {number} [maxLines=2]
 * @returns {string[]}
 */
function wrapCanvasLines(ctx, text, maxWidth, maxLines = 2) {
  const words = cleanLine(text, 240).split(" ").filter(Boolean);
  /** @type {string[]} */
  const lines = [];
  let cur = "";
  for (const w of words) {
    const candidate = cur ? `${cur} ${w}` : w;
    if (ctx.measureText(candidate).width <= maxWidth || !cur) {
      cur = candidate;
    } else {
      lines.push(cur);
      cur = w;
      if (lines.length >= maxLines - 1) {
        const consumed = lines.join(" ").split(" ").filter(Boolean).length;
        let tail = words.slice(consumed).join(" ");
        while (ctx.measureText(tail).width > maxWidth && tail.length > 10) {
          tail = `${tail.slice(0, -4).trimEnd()}...`;
        }
        lines.push(tail);
        return lines;
      }
    }
  }
  if (cur) lines.push(cur);
  return lines.slice(0, maxLines);
}

/**
 * @param {CanvasRenderingContext2D} ctx
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {number} r
 * @param {string | null} fill
 * @param {string | null} stroke
 * @param {number} [lineWidth=2]
 * @returns {void}
 */
function roundRect(ctx, x, y, w, h, r, fill, stroke, lineWidth = 2) {
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") {
    ctx.roundRect(x, y, w, h, r);
  } else {
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }
  if (fill) {
    ctx.fillStyle = fill;
    ctx.fill();
  }
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = lineWidth;
    ctx.stroke();
  }
}

/**
 * @param {string} rawUrl
 * @returns {string}
 */
export function stripOpaqueShareFragmentToken(rawUrl) {
  const str = String(rawUrl || "");
  const hashIdx = str.indexOf("#");
  if (hashIdx === -1) return str;
  const beforeHash = str.slice(0, hashIdx);
  const hashPart = str
    .slice(hashIdx + 1)
    .replace(/(^|&)s=([A-Za-z0-9_-]+)(?=&|$)/g, (match, prefix, token) => {
      if (
        /^[0-9-]+$/.test(token) ||
        /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(token)
      ) {
        return match;
      }
      return `${prefix}s=`;
    });
  return `${beforeHash}#${hashPart}`;
}

const DEFAULT_DISCLAIMER = "Cálculo informativo feito no seu aparelho, sem cadastro.";

/**
 * @param {unknown} raw
 * @returns {string}
 */
function compactCompetencia(raw) {
  const cleaned = cleanLine(raw, 80);
  if (!cleaned) return "";
  if (cleaned.length <= 30) return cleaned;
  const beforeParen = cleaned.split(" (")[0].trim();
  if (beforeParen && beforeParen.length <= 30) {
    const tagMatch = cleaned.match(/\[[^\]]+\]/);
    if (tagMatch && beforeParen.length + tagMatch[0].length + 1 <= 34) {
      return `${beforeParen} ${tagMatch[0]}`;
    }
    return beforeParen;
  }
  const cut = cleaned.slice(0, 30);
  const lastSpace = cut.lastIndexOf(" ");
  return lastSpace > 12 ? cut.slice(0, lastSpace).trimEnd() : cut.trimEnd();
}

/**
 * @param {unknown} text
 * @param {number} [maxLen=140]
 * @returns {string}
 */
function wrapWordSafe(text, maxLen = 140) {
  const normalized = String(text ?? "")
    .replace(/\s+/g, " ")
    .trim();
  if (!normalized) return "";
  if (normalized.length <= maxLen) return normalized;
  const cut = normalized.slice(0, maxLen - 1);
  const lastSpace = cut.lastIndexOf(" ");
  return `${(lastSpace > maxLen * 0.6 ? cut.slice(0, lastSpace) : cut).trimEnd()}…`;
}

/**
 * @param {ShareCardInput} [input]
 * @returns {SafeCardResult}
 */
export function buildSafeCardPayload({
  siteId = "direitos",
  appName = "",
  slug = "",
  title = "",
  subtitle = "",
  category = "Simulador Cívico Offline",
  competencia = "",
  highlights = [],
  legalBasis = "",
  shareUrl = "",
  defaultBaseUrl = "",
} = {}) {
  const pal = CARD_PALETTES[siteId] || CARD_PALETTES.direitos;
  const resolvedApp = cleanLine(appName || pal.appName, 40) || "Ecossistema Aberto BR";
  const safeSlug = String(slug || "").replace(/[^a-z0-9-]/gi, "");
  const safeTitle = cleanLine(title, 92) || resolvedApp;
  const safeSubtitle = wrapWordSafe(subtitle, 120);
  const safeCategory = cleanLine(category, 48) || "Simulador Cívico Offline";
  const safeComp = compactCompetencia(competencia);
  const safeLegal = wrapWordSafe(legalBasis, 140);
  const base = defaultBaseUrl || pal.defaultBaseUrl;

  const urlForPiiCheck = stripOpaqueShareFragmentToken(shareUrl);
  const piiReason = containsPiiInInput({
    title: safeTitle,
    subtitle: safeSubtitle,
    category: safeCategory,
    competencia: safeComp,
    legalBasis: safeLegal,
    shareUrl: urlForPiiCheck,
  });
  if (piiReason) {
    return {
      ok: false,
      error: `Cartão bloqueado para proteger sua privacidade: ${piiReason}`,
    };
  }

  let safeUrl = String(shareUrl || "").trim();
  if (!safeUrl || safeUrl.length > 900) {
    safeUrl = safeSlug ? `${base}${safeSlug}/` : base;
  }

  /** @type {string[]} */
  const cleanHighlights = [];
  for (const rawLine of Array.isArray(highlights) ? highlights : []) {
    const line = wrapWordSafe(rawLine, 124);
    if (!line || line.length < 4) continue;
    if (/Compartilhar|Imprimir|Protocolo|Copiar Resumo|Salvar Cartão/i.test(line)) continue;
    if (/^(?:Privacidade:\s*Sem cadastro|use os botões)/i.test(line)) continue;
    if (containsPiiInInput(line)) continue;
    if (!cleanHighlights.includes(line)) {
      cleanHighlights.push(line);
    }
    if (cleanHighlights.length >= 4) break;
  }

  if (cleanHighlights.length === 0) {
    cleanHighlights.push(DEFAULT_DISCLAIMER);
  }

  const routeHost = base.replace(/^https?:\/\//, "").replace(/\/$/, "");
  const routeLabel = safeSlug ? `${routeHost}/${safeSlug}/` : `${routeHost}/`;

  return {
    ok: true,
    payload: {
      siteId,
      appName: resolvedApp,
      slug: safeSlug,
      title: safeTitle,
      subtitle: safeSubtitle,
      category: safeCategory,
      competencia: safeComp,
      highlights: cleanHighlights,
      legalBasis: safeLegal || DEFAULT_DISCLAIMER,
      qrUrl: safeUrl,
      routeLabel,
    },
  };
}

/**
 * @param {CanvasRenderingContext2D} ctx
 * @param {string} url
 * @param {number} boxX
 * @param {number} boxY
 * @param {number} boxSize
 * @param {CardPalette} pal
 * @param {string} fallbackUrl
 * @returns {void}
 */
function drawQrOnCanvas(ctx, url, boxX, boxY, boxSize, pal, fallbackUrl) {
  let matrix;
  try {
    matrix = encodeQrMatrix(url);
  } catch {
    matrix = encodeQrMatrix(fallbackUrl);
  }
  const quiet = 2;
  const totalModules = matrix.size + quiet * 2;
  const cell = Math.max(2, Math.floor(boxSize / totalModules));
  const actual = cell * totalModules;
  const offsetX = boxX + Math.floor((boxSize - actual) / 2);
  const offsetY = boxY + Math.floor((boxSize - actual) / 2);

  roundRect(ctx, boxX, boxY, boxSize, boxSize, 12, "#FFFFFF", pal.accentBorder, 2);
  ctx.fillStyle = pal.accentInk;
  for (let r = 0; r < matrix.size; r += 1) {
    for (let c = 0; c < matrix.size; c += 1) {
      if (matrix.modules[r][c]) {
        ctx.fillRect(offsetX + (c + quiet) * cell, offsetY + (r + quiet) * cell, cell, cell);
      }
    }
  }
}

/**
 * @param {CanvasRenderingContext2D} ctx
 * @param {string} line
 * @param {number} x
 * @param {number} y
 * @param {number} maxWidth
 * @param {number} fontSize
 * @param {string} sans
 * @param {number} maxLines
 * @returns {void}
 */
function drawHighlightLine(ctx, line, x, y, maxWidth, fontSize, sans, maxLines) {
  const colonIdx = line.indexOf(": ");
  if (colonIdx > 1 && colonIdx <= 36) {
    const label = line.slice(0, colonIdx + 1);
    const rest = line.slice(colonIdx + 1);
    ctx.font = `700 ${fontSize}px ${sans}`;
    const labelW = ctx.measureText(label).width;
    if (labelW < maxWidth * 0.65) {
      ctx.fillStyle = "#182430";
      ctx.fillText(label, x, y);
      ctx.font = `500 ${fontSize}px ${sans}`;
      const firstLineRest = rest.trimStart();
      const firstAvail = maxWidth - labelW - 6;
      if (ctx.measureText(firstLineRest).width <= firstAvail) {
        ctx.fillText(firstLineRest, x + labelW + 6, y);
        return;
      }
      const words = firstLineRest.split(" ");
      let first = "";
      let consumed = 0;
      for (const w of words) {
        const cand = first ? `${first} ${w}` : w;
        if (ctx.measureText(cand).width <= firstAvail || !first) {
          first = cand;
          consumed += 1;
        } else {
          break;
        }
      }
      if (ctx.measureText(first).width <= firstAvail) {
        ctx.fillText(first, x + labelW + 6, y);
        const tail = words.slice(consumed).join(" ");
        if (tail && maxLines > 1) {
          const restLines = wrapCanvasLines(ctx, tail, maxWidth, maxLines - 1);
          const lh = fontSize + 6;
          restLines.forEach((rl, i) => ctx.fillText(rl, x, y + lh * (i + 1)));
        }
        return;
      }
    }
  }
  ctx.font = `500 ${fontSize}px ${sans}`;
  ctx.fillStyle = "#182430";
  const hLines = wrapCanvasLines(ctx, line, maxWidth, maxLines);
  const lh = fontSize + 6;
  hLines.forEach((hl, i) => ctx.fillText(hl, x, y + lh * i));
}

/**
 * @param {HTMLCanvasElement} canvas
 * @param {SafeCardPayload} payload
 * @param {{ format?: "square" | "landscape", palette?: CardPalette | null }} [options]
 * @returns {HTMLCanvasElement}
 */
export function renderResultCardToCanvas(
  canvas,
  payload,
  { format = "square", palette = null } = {},
) {
  if (!canvas || typeof canvas.getContext !== "function") {
    throw new Error("Elemento Canvas indisponível para renderizar o cartão PNG.");
  }
  const pal = palette || CARD_PALETTES[payload?.siteId] || CARD_PALETTES.direitos;
  const isLandscape = format === "landscape";
  const width = isLandscape ? 1200 : 1080;
  const height = isLandscape ? 630 : 1080;
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Contexto 2D indisponível.");

  const sans = 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';
  const serif = 'Georgia, "Iowan Old Style", serif';

  ctx.fillStyle = "#FAF8F3";
  ctx.fillRect(0, 0, width, height);

  const pad = isLandscape ? 32 : 44;
  roundRect(ctx, pad, pad, width - pad * 2, height - pad * 2, 22, "#FFFFFF", "#E2DACB", 2);
  roundRect(ctx, pad + 24, pad + 26, 8, height - (pad + 26) * 2, 4, pal.accent, null);

  const x0 = pad + 52;
  const innerRight = width - pad - 36;
  const contentW = innerRight - x0;

  ctx.textBaseline = "top";
  ctx.font = `700 ${isLandscape ? 26 : 30}px ${serif}`;
  ctx.fillStyle = pal.accent;
  ctx.fillText(payload.appName || pal.appName, x0, pad + 28);

  const badgeText = payload.competencia
    ? `SEM CADASTRO · ${payload.competencia.toUpperCase()}`
    : "100% NO APARELHO · PRIVADO";
  ctx.font = `700 ${isLandscape ? 15 : 16}px ${sans}`;
  const maxBadgeW = contentW * 0.56;
  let shownBadge = badgeText;
  while (ctx.measureText(shownBadge).width + 28 > maxBadgeW && shownBadge.length > 16) {
    shownBadge = `${shownBadge.slice(0, -2).trimEnd()}…`;
  }
  const bw = ctx.measureText(shownBadge).width + 28;
  roundRect(ctx, innerRight - bw, pad + 26, bw, 36, 18, pal.accentSoft, pal.accentBorder, 2);
  ctx.fillStyle = pal.accentInk;
  ctx.fillText(shownBadge, innerRight - bw + 14, pad + 36);

  ctx.font = `600 ${isLandscape ? 17 : 19}px ${sans}`;
  ctx.fillStyle = "#556474";
  ctx.fillText(String(payload.category || "").toUpperCase(), x0, pad + (isLandscape ? 62 : 70));

  const titleSize = isLandscape ? 32 : 42;
  ctx.font = `700 ${titleSize}px ${serif}`;
  ctx.fillStyle = "#182430";
  const titleLines = wrapCanvasLines(ctx, payload.title, contentW, 2);
  let y = pad + (isLandscape ? 92 : 110);
  for (const line of titleLines) {
    ctx.fillText(line, x0, y);
    y += titleSize + 8;
  }

  if (payload.subtitle) {
    ctx.font = `600 ${isLandscape ? 18 : 22}px ${sans}`;
    ctx.fillStyle = pal.accentInk;
    const subLines = wrapCanvasLines(ctx, payload.subtitle, contentW, 1);
    for (const sl of subLines) {
      ctx.fillText(sl, x0, y + 2);
      y += isLandscape ? 26 : 32;
    }
  }

  const qrSize = isLandscape ? 152 : 184;
  const listWidth = isLandscape ? contentW - qrSize - 28 : contentW;
  const maxBoxes = isLandscape ? 3 : 4;
  const footerReserve = isLandscape ? 108 : qrSize + 52;
  const availH = height - pad - footerReserve - (y + (isLandscape ? 10 : 20));
  const gap = isLandscape ? 10 : 14;
  const boxHeight = Math.max(
    isLandscape ? 58 : 96,
    Math.min(isLandscape ? 72 : 116, Math.floor((availH - gap * (maxBoxes - 1)) / maxBoxes)),
  );
  y += isLandscape ? 10 : 20;

  const shown = (payload.highlights || []).slice(0, maxBoxes);
  const hlFontSize = isLandscape ? 18 : 23;
  for (const item of shown) {
    roundRect(ctx, x0, y, listWidth, boxHeight, 12, "#F3EFE6", "#E2DACB", 1.5);
    drawHighlightLine(
      ctx,
      item,
      x0 + 18,
      y + (isLandscape ? 12 : 18),
      listWidth - 36,
      hlFontSize,
      sans,
      isLandscape ? 2 : 3,
    );
    y += boxHeight + gap;
  }

  const showSeparateDisclaimer =
    cleanLine(payload.legalBasis, 200).toLowerCase() !== DEFAULT_DISCLAIMER.toLowerCase();

  if (isLandscape) {
    const qrX = innerRight - qrSize;
    const qrY = pad + 190;
    drawQrOnCanvas(ctx, payload.qrUrl, qrX, qrY, qrSize, pal, pal.defaultBaseUrl);
    ctx.font = `600 14px ${sans}`;
    ctx.fillStyle = "#556474";
    ctx.fillText("Abra por QR Code", qrX, qrY + qrSize + 8);

    const footerY = height - pad - 92;
    ctx.font = `700 18px ${sans}`;
    ctx.fillStyle = pal.accentInk;
    ctx.fillText(payload.routeLabel || pal.defaultBaseUrl, x0, footerY);

    ctx.font = `400 16px ${sans}`;
    ctx.fillStyle = "#3D4C5C";
    const basisLines = wrapCanvasLines(ctx, payload.legalBasis, contentW - qrSize - 24, 2);
    let by = footerY + 26;
    for (const bl of basisLines) {
      ctx.fillText(bl, x0, by);
      by += 20;
    }
    if (showSeparateDisclaimer) {
      ctx.font = `600 14px ${sans}`;
      ctx.fillStyle = "#556474";
      ctx.fillText(DEFAULT_DISCLAIMER, x0, footerY + 70);
    }
  } else {
    const footerY = height - pad - qrSize - 24;
    drawQrOnCanvas(ctx, payload.qrUrl, x0, footerY, qrSize, pal, pal.defaultBaseUrl);
    const textX = x0 + qrSize + 24;
    const textW = innerRight - textX;
    ctx.font = `700 22px ${sans}`;
    ctx.fillStyle = pal.accentInk;
    ctx.fillText(payload.routeLabel || pal.defaultBaseUrl, textX, footerY + 12);

    ctx.font = `400 18px ${sans}`;
    ctx.fillStyle = "#3D4C5C";
    const basisLines = wrapCanvasLines(ctx, payload.legalBasis, textW, 3);
    let by = footerY + 48;
    for (const bl of basisLines) {
      ctx.fillText(bl, textX, by);
      by += 25;
    }
    if (showSeparateDisclaimer) {
      ctx.font = `600 16px ${sans}`;
      ctx.fillStyle = "#556474";
      ctx.fillText(DEFAULT_DISCLAIMER, textX, footerY + qrSize - 24);
    }
  }

  return canvas;
}

/**
 * @param {SafeCardPayload} payload
 * @param {{ format?: "square" | "landscape", filename?: string, palette?: CardPalette | null, doc?: Document | null }} [options]
 * @returns {{ ok: true, dataUrl: string, filename: string } | { ok: false, error: string }}
 */
export function downloadResultCardPng(
  payload,
  { format = "square", filename = "", palette = null, doc = null } = {},
) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  if (!d) {
    throw new Error("Documento indisponível para exportar PNG.");
  }
  const canvas = d.createElement("canvas");
  renderResultCardToCanvas(canvas, payload, { format, palette });
  const dataUrl = typeof canvas.toDataURL === "function" ? canvas.toDataURL("image/png") : "";
  if (!dataUrl) {
    return { ok: false, error: "Canvas indisponível para exportar PNG." };
  }
  const resolvedName =
    filename || `${payload.appName || "ecobr"}-${payload.slug || "resumo"}-${format}.png`;
  const link = d.createElement("a");
  link.href = dataUrl;
  link.download = resolvedName;
  d.body?.appendChild?.(link);
  link.click?.();
  link.remove?.();
  return { ok: true, dataUrl, filename: resolvedName };
}
