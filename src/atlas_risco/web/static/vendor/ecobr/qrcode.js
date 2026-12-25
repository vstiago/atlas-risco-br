// @ts-check
/**
 * Encoder QR Code ISO/IEC 18004 puro offline em JavaScript (modo Byte, nível ECC L, versões 1–20).
 * Gera matriz e elementos SVG puros sem chamadas de rede nem dependências externas.
 */

/**
 * @typedef {object} QrVersionSpec
 * @property {number} total
 * @property {number} rem
 * @property {Array<[number, number, number]>} groups
 */

/**
 * @typedef {object} QrMatrix
 * @property {number} version
 * @property {number} size
 * @property {number} mask
 * @property {boolean[][]} modules
 */

/** @type {Array<QrVersionSpec | null>} */
const QR_VERSION_EC_L = [
  null,
  { total: 26, rem: 0, groups: [[1, 19, 7]] },
  { total: 44, rem: 7, groups: [[1, 34, 10]] },
  { total: 70, rem: 7, groups: [[1, 55, 15]] },
  { total: 100, rem: 7, groups: [[1, 80, 20]] },
  { total: 134, rem: 7, groups: [[1, 108, 26]] },
  { total: 172, rem: 7, groups: [[2, 68, 18]] },
  { total: 196, rem: 0, groups: [[2, 78, 20]] },
  { total: 242, rem: 0, groups: [[2, 97, 24]] },
  { total: 292, rem: 0, groups: [[2, 116, 30]] },
  {
    total: 346,
    rem: 0,
    groups: [
      [2, 68, 18],
      [2, 69, 18],
    ],
  },
  { total: 404, rem: 0, groups: [[4, 81, 20]] },
  {
    total: 466,
    rem: 0,
    groups: [
      [2, 92, 24],
      [2, 93, 24],
    ],
  },
  { total: 532, rem: 0, groups: [[4, 107, 26]] },
  {
    total: 581,
    rem: 3,
    groups: [
      [3, 115, 30],
      [1, 116, 30],
    ],
  },
  {
    total: 655,
    rem: 3,
    groups: [
      [5, 87, 22],
      [1, 88, 22],
    ],
  },
  {
    total: 733,
    rem: 3,
    groups: [
      [5, 98, 24],
      [1, 99, 24],
    ],
  },
  {
    total: 815,
    rem: 3,
    groups: [
      [1, 107, 28],
      [5, 108, 28],
    ],
  },
  {
    total: 901,
    rem: 3,
    groups: [
      [5, 120, 30],
      [1, 121, 30],
    ],
  },
  {
    total: 991,
    rem: 3,
    groups: [
      [3, 113, 28],
      [4, 114, 28],
    ],
  },
  {
    total: 1085,
    rem: 3,
    groups: [
      [3, 107, 28],
      [5, 108, 28],
    ],
  },
];

const ALIGNMENT_POSITIONS = [
  [],
  [],
  [6, 18],
  [6, 22],
  [6, 26],
  [6, 30],
  [6, 34],
  [6, 22, 38],
  [6, 24, 42],
  [6, 26, 46],
  [6, 28, 50],
  [6, 30, 54],
  [6, 32, 58],
  [6, 34, 62],
  [6, 26, 46, 66],
  [6, 26, 48, 70],
  [6, 26, 50, 74],
  [6, 30, 54, 78],
  [6, 30, 56, 82],
  [6, 30, 58, 86],
  [6, 34, 62, 90],
];

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let val = 1;
  for (let i = 0; i < 255; i += 1) {
    GF_EXP[i] = val;
    GF_EXP[i + 255] = val;
    GF_LOG[val] = i;
    val <<= 1;
    if (val & 0x100) {
      val ^= 0x11d;
    }
  }
})();

/**
 * @param {number} a
 * @param {number} b
 * @returns {number}
 */
function gfMul(a, b) {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

/**
 * @param {number} degree
 * @returns {Uint8Array}
 */
function rsGeneratorPoly(degree) {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i += 1) {
    const next = new Uint8Array(poly.length + 1);
    const factor = GF_EXP[i];
    for (let j = 0; j < poly.length; j += 1) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], factor);
    }
    poly = next;
  }
  return poly;
}

/**
 * @param {Uint8Array} dataBytes
 * @param {number} ecLen
 * @returns {Uint8Array}
 */
function rsRemainder(dataBytes, ecLen) {
  const gen = rsGeneratorPoly(ecLen);
  const work = new Uint8Array(dataBytes.length + ecLen);
  work.set(dataBytes, 0);
  for (let i = 0; i < dataBytes.length; i += 1) {
    const coef = work[i];
    if (coef === 0) continue;
    for (let j = 0; j < gen.length; j += 1) {
      work[i + j] ^= gfMul(gen[j], coef);
    }
  }
  return work.slice(dataBytes.length);
}

/**
 * @param {number} version
 * @returns {number}
 */
function dataCapacityBytes(version) {
  const spec = QR_VERSION_EC_L[version];
  if (!spec) throw new Error(`Versão QR inválida: ${version}.`);
  let sum = 0;
  for (const [count, dataLen] of spec.groups) {
    sum += count * dataLen;
  }
  return sum;
}

/**
 * @param {number} byteLen
 * @returns {number}
 */
function chooseVersionForBytePayload(byteLen) {
  for (let v = 1; v < QR_VERSION_EC_L.length; v += 1) {
    const countBits = v <= 9 ? 8 : 16;
    const neededBits = 4 + countBits + byteLen * 8;
    if (neededBits <= dataCapacityBytes(v) * 8) {
      return v;
    }
  }
  throw new Error("Conteúdo excede a capacidade máxima do QR Code (v20-L).");
}

/**
 * @param {Uint8Array} bytes
 * @param {number} version
 * @returns {Uint8Array}
 */
function encodeDataCodewords(bytes, version) {
  const capacity = dataCapacityBytes(version);
  const countBits = version <= 9 ? 8 : 16;
  /** @type {number[]} */
  const bits = [];

  /**
   * @param {number} val
   * @param {number} width
   */
  const pushBits = (val, width) => {
    for (let b = width - 1; b >= 0; b -= 1) {
      bits.push((val >>> b) & 1);
    }
  };

  pushBits(0b0100, 4); // Modo Byte
  pushBits(bytes.length, countBits);
  for (const byte of bytes) {
    pushBits(byte, 8);
  }

  const maxBits = capacity * 8;
  const terminatorLen = Math.min(4, maxBits - bits.length);
  for (let i = 0; i < terminatorLen; i += 1) {
    bits.push(0);
  }
  while (bits.length % 8 !== 0) {
    bits.push(0);
  }

  const codewords = new Uint8Array(capacity);
  let byteIdx = 0;
  for (let i = 0; i < bits.length; i += 8) {
    let cur = 0;
    for (let b = 0; b < 8; b += 1) {
      cur = (cur << 1) | bits[i + b];
    }
    codewords[byteIdx] = cur;
    byteIdx += 1;
  }

  const padBytes = [0xec, 0x11];
  let padIdx = 0;
  while (byteIdx < capacity) {
    codewords[byteIdx] = padBytes[padIdx % 2];
    byteIdx += 1;
    padIdx += 1;
  }
  return codewords;
}

/**
 * @param {Uint8Array} dataCodewords
 * @param {number} version
 * @returns {number[]}
 */
function interleaveCodewords(dataCodewords, version) {
  const spec = QR_VERSION_EC_L[version];
  if (!spec) throw new Error(`Versão QR inválida: ${version}.`);
  /** @type {Uint8Array[]} */
  const dataBlocks = [];
  /** @type {Uint8Array[]} */
  const ecBlocks = [];
  let offset = 0;
  let maxDataLen = 0;
  let maxEcLen = 0;

  for (const [count, dataLen, ecLen] of spec.groups) {
    maxDataLen = Math.max(maxDataLen, dataLen);
    maxEcLen = Math.max(maxEcLen, ecLen);
    for (let i = 0; i < count; i += 1) {
      const slice = dataCodewords.slice(offset, offset + dataLen);
      offset += dataLen;
      dataBlocks.push(slice);
      ecBlocks.push(rsRemainder(slice, ecLen));
    }
  }

  /** @type {number[]} */
  const finalBits = [];
  /** @param {number} val */
  const appendByte = (val) => {
    for (let b = 7; b >= 0; b -= 1) {
      finalBits.push((val >>> b) & 1);
    }
  };

  for (let i = 0; i < maxDataLen; i += 1) {
    for (const blk of dataBlocks) {
      if (i < blk.length) appendByte(blk[i]);
    }
  }
  for (let i = 0; i < maxEcLen; i += 1) {
    for (const blk of ecBlocks) {
      if (i < blk.length) appendByte(blk[i]);
    }
  }
  for (let r = 0; r < spec.rem; r += 1) {
    finalBits.push(0);
  }
  return finalBits;
}

/**
 * @param {Uint8Array[]} grid
 * @param {boolean[][]} isFunc
 * @param {number} top
 * @param {number} left
 * @returns {void}
 */
function drawFinder(grid, isFunc, top, left) {
  const size = grid.length;
  for (let r = -1; r <= 7; r += 1) {
    for (let c = -1; c <= 7; c += 1) {
      const rr = top + r;
      const cc = left + c;
      if (rr < 0 || rr >= size || cc < 0 || cc >= size) continue;
      const inOuter = r === 0 || r === 6 || c === 0 || c === 6;
      const inCore = r >= 2 && r <= 4 && c >= 2 && c <= 4;
      const dark = r >= 0 && r <= 6 && c >= 0 && c <= 6 && (inOuter || inCore);
      grid[rr][cc] = dark ? 1 : 0;
      isFunc[rr][cc] = true;
    }
  }
}

/**
 * @param {Uint8Array[]} grid
 * @param {boolean[][]} isFunc
 * @param {number} centerRow
 * @param {number} centerCol
 * @returns {void}
 */
function drawAlignment(grid, isFunc, centerRow, centerCol) {
  for (let r = -2; r <= 2; r += 1) {
    for (let c = -2; c <= 2; c += 1) {
      const rr = centerRow + r;
      const cc = centerCol + c;
      const dark = Math.max(Math.abs(r), Math.abs(c)) !== 1;
      grid[rr][cc] = dark ? 1 : 0;
      isFunc[rr][cc] = true;
    }
  }
}

/**
 * @param {number} version
 * @returns {{ grid: Uint8Array[], isFunc: boolean[][] }}
 */
function reserveFunctionPatterns(version) {
  const size = 17 + 4 * version;
  const grid = Array.from({ length: size }, () => new Uint8Array(size));
  /** @type {boolean[][]} */
  const isFunc = Array.from({ length: size }, () => new Array(size).fill(false));

  drawFinder(grid, isFunc, 0, 0);
  drawFinder(grid, isFunc, 0, size - 7);
  drawFinder(grid, isFunc, size - 7, 0);

  for (let i = 8; i < size - 8; i += 1) {
    grid[6][i] = i % 2 === 0 ? 1 : 0;
    grid[i][6] = i % 2 === 0 ? 1 : 0;
    isFunc[6][i] = true;
    isFunc[i][6] = true;
  }

  const centers = ALIGNMENT_POSITIONS[version];
  for (const r of centers) {
    for (const c of centers) {
      const overlapsFinder =
        (r <= 8 && c <= 8) || (r <= 8 && c >= size - 9) || (r >= size - 9 && c <= 8);
      if (!overlapsFinder) {
        drawAlignment(grid, isFunc, r, c);
      }
    }
  }

  // Dark module fixo
  grid[size - 8][8] = 1;
  isFunc[size - 8][8] = true;

  // Áreas reservadas de Format Info
  for (let i = 0; i <= 8; i += 1) {
    isFunc[8][i] = true;
    isFunc[i][8] = true;
  }
  for (let i = 0; i < 8; i += 1) {
    isFunc[8][size - 1 - i] = true;
    isFunc[size - 1 - i][8] = true;
  }

  // Áreas reservadas de Version Info (V7+)
  if (version >= 7) {
    for (let i = 0; i < 6; i += 1) {
      for (let j = 0; j < 3; j += 1) {
        isFunc[i][size - 11 + j] = true;
        isFunc[size - 11 + j][i] = true;
      }
    }
  }

  return { grid, isFunc };
}

/**
 * @param {Uint8Array[]} grid
 * @param {boolean[][]} isFunc
 * @param {number[]} bitStream
 * @returns {void}
 */
function placeDataBits(grid, isFunc, bitStream) {
  const size = grid.length;
  let bitIdx = 0;
  let upward = true;

  for (let col = size - 1; col >= 1; col -= 2) {
    if (col === 6) col -= 1;
    for (let step = 0; step < size; step += 1) {
      const r = upward ? size - 1 - step : step;
      for (let dx = 0; dx < 2; dx += 1) {
        const c = col - dx;
        if (!isFunc[r][c]) {
          grid[r][c] = bitIdx < bitStream.length ? bitStream[bitIdx] : 0;
          bitIdx += 1;
        }
      }
    }
    upward = !upward;
  }
}

/**
 * @param {number} maskId
 * @param {number} r
 * @param {number} c
 * @returns {boolean}
 */
function maskBit(maskId, r, c) {
  switch (maskId) {
    case 0:
      return (r + c) % 2 === 0;
    case 1:
      return r % 2 === 0;
    case 2:
      return c % 3 === 0;
    case 3:
      return (r + c) % 3 === 0;
    case 4:
      return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
    case 5:
      return ((r * c) % 2) + ((r * c) % 3) === 0;
    case 6:
      return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
    case 7:
      return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
    default:
      return false;
  }
}

/**
 * @param {number} maskId
 * @returns {number}
 */
function formatBitsForMask(maskId) {
  // Nível L = 0b01 -> 5 bits de dados = (0b01 << 3) | maskId
  const data = (0b01 << 3) | maskId;
  let rem = data << 10;
  for (let i = 4; i >= 0; i -= 1) {
    if ((rem >>> (i + 10)) & 1) {
      rem ^= 0x537 << i;
    }
  }
  return (((data << 10) | rem) ^ 0x5412) & 0x7fff;
}

/**
 * @param {number} version
 * @returns {number}
 */
function versionBits(version) {
  let rem = version << 12;
  for (let i = 5; i >= 0; i -= 1) {
    if ((rem >>> (i + 12)) & 1) {
      rem ^= 0x1f25 << i;
    }
  }
  return ((version << 12) | rem) & 0x3ffff;
}

/**
 * @param {Uint8Array[]} grid
 * @param {number} version
 * @param {number} maskId
 * @returns {void}
 */
function writeFormatAndVersion(grid, version, maskId) {
  const size = grid.length;
  const fmt = formatBitsForMask(maskId);

  for (let i = 0; i < 6; i += 1) {
    const bit = (fmt >>> (14 - i)) & 1;
    grid[8][i] = bit;
    grid[size - 1 - i][8] = bit;
  }
  const bit6 = (fmt >>> 8) & 1;
  grid[8][7] = bit6;
  grid[size - 7][8] = bit6;
  const bit7 = (fmt >>> 7) & 1;
  grid[8][8] = bit7;
  grid[8][size - 8] = bit7;
  const bit8 = (fmt >>> 6) & 1;
  grid[7][8] = bit8;
  grid[8][size - 7] = bit8;
  for (let i = 9; i < 15; i += 1) {
    const bit = (fmt >>> (14 - i)) & 1;
    grid[14 - i][8] = bit;
    grid[8][size - 15 + i] = bit;
  }

  if (version >= 7) {
    const vBits = versionBits(version);
    for (let i = 0; i < 18; i += 1) {
      const bit = (vBits >>> i) & 1;
      const a = Math.floor(i / 3);
      const b = size - 11 + (i % 3);
      grid[a][b] = bit;
      grid[b][a] = bit;
    }
  }
}

/**
 * @param {Uint8Array[]} grid
 * @returns {number}
 */
function scorePenalty(grid) {
  const size = grid.length;
  let penalty = 0;

  // Regra 1: >= 5 módulos seguidos da mesma cor
  /**
   * @param {boolean} isRow
   * @param {number} idx
   */
  const runScoreLine = (isRow, idx) => {
    let runColor = -1;
    let runLen = 0;
    for (let k = 0; k < size; k += 1) {
      const val = isRow ? grid[idx][k] : grid[k][idx];
      if (val === runColor) {
        runLen += 1;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        runColor = val;
        runLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);
  };
  for (let i = 0; i < size; i += 1) {
    runScoreLine(true, i);
    runScoreLine(false, i);
  }

  // Regra 2: blocos 2x2 da mesma cor
  for (let r = 0; r < size - 1; r += 1) {
    for (let c = 0; c < size - 1; c += 1) {
      const v = grid[r][c];
      if (v === grid[r][c + 1] && v === grid[r + 1][c] && v === grid[r + 1][c + 1]) {
        penalty += 3;
      }
    }
  }

  // Regra 3: padrão finder-like 1:1:3:1:1
  /** @param {Uint8Array} line */
  const finderCheck = (line) => {
    for (let i = 0; i <= size - 11; i += 1) {
      const p1 =
        line[i] === 1 &&
        line[i + 1] === 0 &&
        line[i + 2] === 1 &&
        line[i + 3] === 1 &&
        line[i + 4] === 1 &&
        line[i + 5] === 0 &&
        line[i + 6] === 1 &&
        line[i + 7] === 0 &&
        line[i + 8] === 0 &&
        line[i + 9] === 0 &&
        line[i + 10] === 0;
      const p2 =
        line[i] === 0 &&
        line[i + 1] === 0 &&
        line[i + 2] === 0 &&
        line[i + 3] === 0 &&
        line[i + 4] === 1 &&
        line[i + 5] === 0 &&
        line[i + 6] === 1 &&
        line[i + 7] === 1 &&
        line[i + 8] === 1 &&
        line[i + 9] === 0 &&
        line[i + 10] === 1;
      if (p1 || p2) penalty += 40;
    }
  };
  const colLine = new Uint8Array(size);
  for (let r = 0; r < size; r += 1) finderCheck(grid[r]);
  for (let c = 0; c < size; c += 1) {
    for (let r = 0; r < size; r += 1) colLine[r] = grid[r][c];
    finderCheck(colLine);
  }

  // Regra 4: proporção de módulos escuros
  let darkCount = 0;
  for (let r = 0; r < size; r += 1) {
    for (let c = 0; c < size; c += 1) {
      darkCount += grid[r][c];
    }
  }
  const pct = (darkCount * 100) / (size * size);
  const steps = Math.floor(Math.abs(pct - 50) / 5);
  penalty += steps * 10;

  return penalty;
}

/**
 * @param {string} text
 * @returns {QrMatrix}
 */
export function encodeQrMatrix(text) {
  const bytes = new TextEncoder().encode(String(text ?? ""));
  const version = chooseVersionForBytePayload(bytes.length);
  const dataCodewords = encodeDataCodewords(bytes, version);
  const bitStream = interleaveCodewords(dataCodewords, version);

  const { grid: baseGrid, isFunc } = reserveFunctionPatterns(version);
  placeDataBits(baseGrid, isFunc, bitStream);

  const size = baseGrid.length;
  /** @type {Uint8Array[] | null} */
  let bestGrid = null;
  let bestMask = 0;
  let bestPenalty = Number.POSITIVE_INFINITY;

  for (let mask = 0; mask < 8; mask += 1) {
    const candidate = baseGrid.map((row) => new Uint8Array(row));
    for (let r = 0; r < size; r += 1) {
      for (let c = 0; c < size; c += 1) {
        if (!isFunc[r][c] && maskBit(mask, r, c)) {
          candidate[r][c] ^= 1;
        }
      }
    }
    writeFormatAndVersion(candidate, version, mask);
    const pen = scorePenalty(candidate);
    if (pen < bestPenalty) {
      bestPenalty = pen;
      bestMask = mask;
      bestGrid = candidate;
    }
  }

  if (!bestGrid) {
    throw new Error("Falha ao selecionar máscara QR.");
  }

  return {
    version,
    size,
    mask: bestMask,
    modules: bestGrid.map((row) => Array.from(row, (v) => v === 1)),
  };
}

/**
 * @param {QrMatrix} matrix
 * @param {number} [quietZone=4]
 * @returns {{ viewBoxSize: number, pathData: string }}
 */
export function qrMatrixToSvgPath(matrix, quietZone = 4) {
  const size = matrix.size;
  const q = Math.max(0, Number(quietZone) || 0);
  const viewBoxSize = size + q * 2;
  /** @type {string[]} */
  const parts = [];

  for (let r = 0; r < size; r += 1) {
    let runStart = -1;
    for (let c = 0; c <= size; c += 1) {
      const dark = c < size ? matrix.modules[r][c] : false;
      if (dark && runStart === -1) {
        runStart = c;
      } else if (!dark && runStart !== -1) {
        const w = c - runStart;
        parts.push(`M${runStart + q},${r + q}h${w}v1h-${w}z`);
        runStart = -1;
      }
    }
  }

  return {
    viewBoxSize,
    pathData: parts.join(""),
  };
}

/**
 * @param {Document} doc
 * @param {string} text
 * @param {{ size?: number, label?: string, darkColor?: string, lightColor?: string }} [options]
 * @returns {SVGElement}
 */
export function createQrSvgElement(
  doc,
  text,
  { size = 168, label = "QR Code da simulação", darkColor = "#182430", lightColor = "#ffffff" } = {},
) {
  const matrix = encodeQrMatrix(text);
  const { viewBoxSize, pathData } = qrMatrixToSvgPath(matrix, 4);
  const svgNs = "http://www.w3.org/2000/svg";

  const svg = doc.createElementNS(svgNs, "svg");
  svg.setAttribute("xmlns", svgNs);
  svg.setAttribute("viewBox", `0 0 ${viewBoxSize} ${viewBoxSize}`);
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", label);
  svg.setAttribute("shape-rendering", "crispEdges");

  const bg = doc.createElementNS(svgNs, "rect");
  bg.setAttribute("width", String(viewBoxSize));
  bg.setAttribute("height", String(viewBoxSize));
  bg.setAttribute("fill", lightColor);

  const path = doc.createElementNS(svgNs, "path");
  path.setAttribute("d", pathData);
  path.setAttribute("fill", darkColor);

  svg.appendChild(bg);
  svg.appendChild(path);
  return svg;
}

export const __QR_TEST_INTERNALS = {
  QR_VERSION_EC_L,
  dataCapacityBytes,
  formatBitsForMask,
  versionBits,
  rsRemainder,
};
