/**
 * Gerador offline de Cartão Visual PNG (1080×1080 ou 1200×630) com QR Code via Canvas 2D.
 * Funciona 100% no aparelho, sem cadastro, fontes externas ou envio a servidores.
 */

import { containsPiiInInput } from "./pii-guard.js";
import { encodeQrMatrix } from "./qrcode.js";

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
  atlas: {
    appName: "atlas-risco-br",
    accent: "#156599",
    accentSoft: "#E9F3FA",
    accentInk: "#0D4266",
    accentBorder: "#B8D8EE",
    defaultBaseUrl: "https://vstiago.github.io/atlas-risco-br/",
  },
});

function cleanLine(text, maxLen = 104) {
  const normalized = String(text ?? "")
    .replace(/\s+/g, " ")
    .trim();
  if (!normalized) return "";
  return normalized.length > maxLen ? `${normalized.slice(0, maxLen - 3).trimEnd()}...` : normalized;
}

function wrapCanvasLines(ctx, text, maxWidth, maxLines = 2) {
  const words = cleanLine(text, 240).split(" ").filter(Boolean);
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

export function buildSafeCardPayload({
  siteId = "direitos",
  appName = "",
  slug = "",
  title = "",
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
  const safeCategory = cleanLine(category, 48) || "Simulador Cívico Offline";
  const safeComp = cleanLine(competencia, 32);
  const safeLegal = cleanLine(legalBasis, 110);
  const base = defaultBaseUrl || pal.defaultBaseUrl;

  const urlForPiiCheck = stripOpaqueShareFragmentToken(shareUrl);
  const piiReason = containsPiiInInput({
    title: safeTitle,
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

  const cleanHighlights = [];
  for (const rawLine of Array.isArray(highlights) ? highlights : []) {
    const line = cleanLine(rawLine, 108);
    if (!line || line.length < 4) continue;
    if (/Compartilhar|Imprimir|Protocolo|Copiar Resumo|Salvar Cartão/i.test(line)) continue;
    if (containsPiiInInput(line)) continue;
    if (!cleanHighlights.includes(line)) {
      cleanHighlights.push(line);
    }
    if (cleanHighlights.length >= 4) break;
  }

  if (cleanHighlights.length === 0) {
    cleanHighlights.push("Cálculo informativo feito no seu aparelho, sem cadastro.");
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
      category: safeCategory,
      competencia: safeComp,
      highlights: cleanHighlights,
      legalBasis:
        safeLegal || "Cálculo informativo feito no seu aparelho, sem cadastro.",
      qrUrl: safeUrl,
      routeLabel,
    },
  };
}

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
  ctx.font = `700 ${isLandscape ? 16 : 18}px ${sans}`;
  const bw = ctx.measureText(badgeText).width + 28;
  roundRect(ctx, innerRight - bw, pad + 26, bw, 36, 18, pal.accentSoft, pal.accentBorder, 2);
  ctx.fillStyle = pal.accentInk;
  ctx.fillText(badgeText, innerRight - bw + 14, pad + 35);

  ctx.font = `600 ${isLandscape ? 18 : 20}px ${sans}`;
  ctx.fillStyle = "#556474";
  ctx.fillText(String(payload.category || "").toUpperCase(), x0, pad + (isLandscape ? 62 : 70));

  const titleSize = isLandscape ? 34 : 44;
  ctx.font = `700 ${titleSize}px ${serif}`;
  ctx.fillStyle = "#182430";
  const titleLines = wrapCanvasLines(ctx, payload.title, contentW, 2);
  let y = pad + (isLandscape ? 94 : 114);
  for (const line of titleLines) {
    ctx.fillText(line, x0, y);
    y += titleSize + 8;
  }

  const qrSize = isLandscape ? 156 : 184;
  const listWidth = isLandscape ? contentW - qrSize - 28 : contentW;
  const boxHeight = isLandscape ? 60 : 112;
  const gap = isLandscape ? 10 : 16;
  y += isLandscape ? 10 : 24;

  const maxBoxes = isLandscape ? 3 : 4;
  const shown = (payload.highlights || []).slice(0, maxBoxes);
  ctx.font = `500 ${isLandscape ? 19 : 25}px ${sans}`;
  for (const item of shown) {
    roundRect(ctx, x0, y, listWidth, boxHeight, 12, "#F3EFE6", "#E2DACB", 1.5);
    ctx.fillStyle = "#182430";
    const hLines = wrapCanvasLines(ctx, item, listWidth - 36, isLandscape ? 2 : 3);
    let ly = y + (isLandscape ? 10 : 18);
    for (const hl of hLines) {
      ctx.fillText(hl, x0 + 18, ly);
      ly += isLandscape ? 22 : 30;
    }
    y += boxHeight + gap;
  }

  if (isLandscape) {
    const qrX = innerRight - qrSize;
    const qrY = pad + 196;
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
    const basisLines = wrapCanvasLines(ctx, payload.legalBasis, contentW, 2);
    let by = footerY + 26;
    for (const bl of basisLines) {
      ctx.fillText(bl, x0, by);
      by += 20;
    }
    ctx.font = `600 15px ${sans}`;
    ctx.fillStyle = "#556474";
    ctx.fillText(
      "Cálculo informativo feito no seu aparelho, sem cadastro.",
      x0,
      footerY + 68,
    );
  } else {
    const footerY = height - pad - qrSize - 28;
    drawQrOnCanvas(ctx, payload.qrUrl, x0, footerY, qrSize, pal, pal.defaultBaseUrl);
    const textX = x0 + qrSize + 24;
    const textW = innerRight - textX;
    ctx.font = `700 22px ${sans}`;
    ctx.fillStyle = pal.accentInk;
    ctx.fillText(payload.routeLabel || pal.defaultBaseUrl, textX, footerY + 12);

    ctx.font = `400 19px ${sans}`;
    ctx.fillStyle = "#3D4C5C";
    const basisLines = wrapCanvasLines(ctx, payload.legalBasis, textW, 3);
    let by = footerY + 48;
    for (const bl of basisLines) {
      ctx.fillText(bl, textX, by);
      by += 26;
    }
    ctx.font = `600 17px ${sans}`;
    ctx.fillStyle = "#556474";
    ctx.fillText("Cálculo informativo feito no seu aparelho, sem cadastro.", textX, footerY + qrSize - 24);
  }

  return canvas;
}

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
