// @ts-check
/**
 * Proteção centralizada contra dados pessoais identificáveis (PII) no navegador.
 * Impede inclusão acidental de CPF, CNPJ, NIS, e-mail, telefone, CEP ou chaves pessoais
 * em links compartilháveis, cartões PNG, sessionStorage e chamadas WebMCP.
 */

/**
 * @typedef {object} PiiOptions
 * @property {readonly string[]} [ignoreLabels]
 * @property {Iterable<string>} [extraForbiddenKeys]
 * @property {Iterable<string>} [allowedKeys]
 * @property {boolean} [rejectEmptyForbiddenKeys]
 */

/** @type {Set<string>} */
export const FORBIDDEN_PII_KEYS = new Set([
  "cpf",
  "cnpj",
  "nis",
  "pis",
  "pasep",
  "nit",
  "nome",
  "nome_completo",
  "nome_estudante",
  "nome_aluno",
  "razao_social",
  "nome_fantasia",
  "name",
  "full_name",
  "primeiro_nome",
  "sobrenome",
  "endereco",
  "address",
  "logradouro",
  "cep",
  "rg",
  "telefone",
  "celular",
  "whatsapp",
  "phone",
  "email",
  "data_nascimento",
  "birth_date",
  "cns",
  "numero_cns",
  "cartao_sus",
  "inscricao_estadual",
  "ie",
  "inscricao_municipal",
  "im",
  "titulo_eleitor",
  "titulo_eleitoral",
  "ctps",
  "mae",
  "nome_mae",
  "pai",
  "nome_pai",
  "numero_carteirinha",
  "carteirinha",
  "codigo_reserva",
  "localizador",
  "localizador_pnr",
  "pnr",
  "numero_bilhete",
  "unidade_consumidora",
  "numero_uc",
  "codigo_cliente",
  "numero_contrato",
  "contrato_fies",
  "numero_protocolo",
  "prontuario",
  "numero_lme",
  "numero_receita",
  "cid",
  "cid10",
  "cid11",
  "placa",
  "chassi",
  "renavam",
  "numero_cnh",
  "cnh",
  "registro_cnh",
  "ait",
  "auto_infracao",
  "numero_ait",
  "bilhete_onibus",
  "localizador_onibus",
  "numero_cie",
  "numero_ciptea",
  "numero_tce",
  "numero_dne",
  "id_jovem_codigo",
  "numero_cadunico",
  "codigo_familiar",
  "comprovante_doacao_numero",
  "crm",
  "numero_processo",
  "passaporte",
  "chave_pix",
  "pix",
  "conta_bancaria",
  "numero_conta",
  "agencia",
  "numero_cartao",
  "cartao_credito",
  "cvv",
  "codigo_barras",
  "linha_digitavel",
  "e2e_id",
  "id_transacao",
  "numero_bo",
  "boletim_ocorrencia",
  "senha",
  "token",
  "numero_recibo_irpf",
  "recibo_irpf",
  "numero_vara",
  "oab",
  "numero_oab",
  "numero_autos",
  "processo_judicial",
  "certidao_nascimento",
  "certidao_casamento",
  "nome_alimentando",
  "nome_alimentante",
  "nome_filho",
  "nome_ex_conjuge",
  "laudo_numero",
  "chave_nfe",
  "numero_nfe",
  "chave_nfse",
  "numero_nfse",
  "matricula",
  "numero_matricula",
  "ra",
  "registro_academico",
  "matricula_imovel",
  "inscricao_imobiliaria",
  "iptu_numero",
  "nome_locador",
  "nome_locatario",
  "nome_fiador",
  "creci",
  "numero_creci",
  "esocial_codigo",
  "codigo_acesso_esocial",
  "codigo_acesso_simples",
  "codigo_acesso",
  "numero_dae",
  "nis_empregado",
  "numero_recibo_dasn",
  "numero_inscricao_enem",
  "inscricao_enem",
  "numero_enem",
  "redacao-rascunho",
  "texto_rascunho",
  "ciptea",
]);

/** @type {RegExp} */
export const PII_FIELD_DENYLIST_RE = new RegExp(
  `^(?:${Array.from(FORBIDDEN_PII_KEYS, (k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})$`,
  "i",
);

/** @type {readonly (readonly [string, RegExp])[]} */
export const PII_VALUE_PATTERNS = Object.freeze([
  ["CPF formatado", /\b\d{3}\.\d{3}\.\d{3}-\d{2}\b/],
  ["CPF com espaços", /(?<!\d)\d{3}\s\d{3}\s\d{3}\s\d{2}(?!\d)/],
  ["CNPJ formatado", /\b\d{2}\.\d{3}\.\d{3}\/\d{4}-\d{2}\b/],
  ["NIS/PIS/PASEP formatado", /\b\d{3}\.\d{5}\.\d{2}-\d\b/],
  ["Chave NF-e (44 dígitos)", /(?<!\d)\d{44}(?!\d)/],
  ["CEP formatado", /(?<!\d)\d{5}-\d{3}(?!\d)/],
  ["Telefone/celular", /(?<!\d)(?:\+55\s*)?\(?\d{2}\)?\s*9?\d{4}-\d{4}(?!\d)/],
  ["Sequência de 14 dígitos", /(?<!\d)(?<!\d\.)\d{14}(?!\d)/],
  ["Inscrição ENEM (12 dígitos)", /(?<!\d\.)\b2\d{11}\b/],
  ["Sequência de 11 dígitos", /(?<!\d)(?<!\d\.)\d{11}(?!\d)/],
  ["Chave Pix aleatória (UUID)", /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/i],
  ["E-mail", /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/],
  ["RG formatado", /\b\d{1,2}\.\d{3}\.\d{3}-[\dxX]\b/],
  ["Código CID", /\bCID[-\s]?(?:10|11)?\s*:?\s*[A-Z]\d{2}(?:\.\d)?\b/i],
]);

/**
 * @param {unknown} text
 * @param {{ ignoreLabels?: readonly string[] }} [options]
 * @returns {string | null}
 */
export function containsPiiValue(text, { ignoreLabels = [] } = {}) {
  const str = String(text ?? "");
  if (!str) return null;
  const ignore = new Set(ignoreLabels);
  for (const [label, regex] of PII_VALUE_PATTERNS) {
    if (ignore.has(label)) continue;
    if (regex.test(str)) {
      return `Possível dado pessoal (${label}) detectado.`;
    }
  }
  return null;
}

/**
 * @param {unknown} value
 * @param {PiiOptions} [opts]
 * @returns {string[]}
 */
export function detectPII(value, opts = {}) {
  /** @type {string[]} */
  const hits = [];
  if (value === null || value === undefined) return hits;
  if (typeof value === "number" && !Number.isInteger(value)) return hits;
  const str = String(value);
  const ignore = new Set(opts?.ignoreLabels || []);
  for (const [label, regex] of PII_VALUE_PATTERNS) {
    if (ignore.has(label)) continue;
    if (regex.test(str)) {
      hits.push(label);
    }
  }
  return hits;
}

/**
 * @param {unknown} value
 * @param {Set<object>} [seen]
 * @param {PiiOptions} [opts]
 * @returns {string | null}
 */
export function containsPiiInInput(value, seen = new Set(), opts = {}) {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") {
    return containsPiiValue(value, opts);
  }
  if (typeof value === "number") {
    return Number.isInteger(value) ? containsPiiValue(String(value), opts) : null;
  }
  if (typeof value === "bigint") {
    return containsPiiValue(value.toString(), opts);
  }
  if (typeof value !== "object") return null;
  if (seen.has(value)) return null;
  seen.add(value);

  if (Array.isArray(value)) {
    for (const item of value) {
      const reason = containsPiiInInput(item, seen, opts);
      if (reason) return reason;
    }
    return null;
  }

  const extraKeys = opts?.extraForbiddenKeys
    ? new Set(Array.from(opts.extraForbiddenKeys, (k) => String(k).trim().toLowerCase()))
    : null;
  const allowedKeys = opts?.allowedKeys
    ? new Set(Array.from(opts.allowedKeys, (k) => String(k).trim().toLowerCase()))
    : null;
  const checkEmptyKeys = Boolean(opts?.rejectEmptyForbiddenKeys);

  for (const [rawKey, v] of Object.entries(value)) {
    const normKey = String(rawKey).trim().toLowerCase();
    const isExplicitlyAllowed = Boolean(allowedKeys?.has(normKey));
    const isForbidden =
      !isExplicitlyAllowed &&
      (FORBIDDEN_PII_KEYS.has(normKey) || Boolean(extraKeys?.has(normKey)));
    const hasValue = v !== null && v !== undefined && String(v).trim() !== "";
    if (isForbidden && (checkEmptyKeys || hasValue)) {
      return `Campo identificador '${rawKey}' não é permitido sem cadastro pessoal.`;
    }
    const nested = containsPiiInInput(v, seen, opts);
    if (nested) return nested;
  }
  return null;
}

/**
 * @param {unknown} value
 * @param {string} [contextMessage=""]
 * @param {PiiOptions} [opts]
 * @returns {void}
 */
export function assertZeroPii(value, contextMessage = "", opts = {}) {
  const reason = containsPiiInInput(value, new Set(), { rejectEmptyForbiddenKeys: true, ...opts });
  if (reason) {
    throw new Error(contextMessage ? `${contextMessage}: ${reason}` : reason);
  }
}
