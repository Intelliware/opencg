// Structured log lines for the TypeScript services (MCP server, admin UI server).
// Mirrors `opencg_shared.logs` in Python: the same fields, the same redaction
// rules. Both implementations run `packages/shared/log-redaction-cases.json`.
//
// No Node or OpenTelemetry imports: the admin UI's client bundles import this
// package for its wire types.

export type LogLevel = "debug" | "info" | "warning" | "error" | "critical";

export type LogFields = Record<string, unknown>;

export interface LogLine {
  time: string;
  level: LogLevel;
  service: string;
  message: string;
  trace_id?: string;
  span_id?: string;
  correlation_id?: string;
  [field: string]: unknown;
}

export const REDACTED = "[REDACTED]";
const MAX_FIELD_DEPTH = 3;

function maskPair(_match: string, name: string, separator: string, value: string): string {
  const quote = value.startsWith('"') || value.startsWith("'") ? value[0] : "";
  return `${name}${separator}${quote}${REDACTED}${quote}`;
}

type Replacement = string | ((match: string, ...groups: string[]) => string);

const TEXT_RULES: ReadonlyArray<readonly [RegExp, Replacement]> = [
  [/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*/g, REDACTED],
  [/\b(?:sk-|ock_)[A-Za-z0-9_-]{16,}/g, REDACTED],
  [/([A-Za-z][A-Za-z0-9+.-]*:\/\/)[^/\s@]+@/g, `$1${REDACTED}@`],
  [/\b(bearer\s+)[A-Za-z0-9._~+/=-]+/gi, `$1${REDACTED}`],
  // `name=value`, `name: value`, `"name": "value"` or `'name': 'value'`; a quoted
  // value is masked whole, spaces and all.
  [
    /\b(password|passwd|secret|client_secret|api_key|api-key|apikey|token|access_token|refresh_token|id_token)(["']?\s*[=:]\s*)("[^"]*"|'[^']*'|[^\s"',;&]+)/gi,
    maskPair as Replacement,
  ],
];

const SENSITIVE_FIELDS = new Set([
  "authorization",
  "cookie",
  "set_cookie",
  "password",
  "passwd",
  "secret",
  "client_secret",
  "token",
  "access_token",
  "refresh_token",
  "id_token",
  "api_key",
  "apikey",
  "x_api_key",
  "query",
  "text",
  "content",
  "body",
  "fragments",
  "prompt",
  "response",
]);

const RESERVED_FIELDS = new Set([
  "time",
  "level",
  "service",
  "message",
  "logger",
  "trace_id",
  "span_id",
  "correlation_id",
  "exception",
]);

/** Mask bearer tokens, JWTs, keys, URL credentials and secret `name=value` pairs. */
export function redactLogText(text: string): string {
  let out = text;
  for (const [pattern, replacement] of TEXT_RULES) {
    out =
      typeof replacement === "string"
        ? out.replace(pattern, replacement)
        : out.replace(pattern, replacement as (match: string, ...groups: string[]) => string);
  }
  return out;
}

function sensitive(key: string): boolean {
  return SENSITIVE_FIELDS.has(key.toLowerCase().replace(/-/g, "_"));
}

function isPlainObject(value: object): boolean {
  const proto = Object.getPrototypeOf(value) as unknown;
  return proto === Object.prototype || proto === null;
}

function redactValue(value: unknown, depth: number): unknown {
  if (typeof value === "string") return redactLogText(value);
  if (Array.isArray(value)) return value.map((v) => redactValue(v, depth));
  if (value instanceof Set) return [...value].map((v) => redactValue(v, depth));
  if (value !== null && typeof value === "object" && !isPlainObject(value)) {
    // URLs, errors, dates, ...: their string form, redacted.
    return redactLogText(String(value));
  }
  if (value !== null && typeof value === "object") {
    if (depth > MAX_FIELD_DEPTH) return REDACTED;
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      out[k] = sensitive(k) ? REDACTED : redactValue(v, depth + 1);
    }
    return out;
  }
  return value;
}

/** Mask sensitive field names and apply the text rules to every string. */
export function redactLogFields(fields: LogFields): LogFields {
  return redactValue(fields, 1) as LogFields;
}

export interface BuildLogLineOptions {
  service: string;
  level: LogLevel;
  message: string;
  fields?: LogFields;
  traceId?: string;
  spanId?: string;
  correlationId?: string;
  time?: Date;
}

/**
 * One redacted log line. `fields` can't overwrite the reserved keys; absent
 * IDs leave their keys out.
 */
export function buildLogLine(options: BuildLogLineOptions): LogLine {
  const line: LogLine = {
    time: (options.time ?? new Date()).toISOString(),
    level: options.level,
    service: options.service,
    message: redactLogText(options.message),
  };
  if (options.traceId) line.trace_id = options.traceId;
  if (options.spanId) line.span_id = options.spanId;
  if (options.correlationId) line.correlation_id = redactLogText(options.correlationId);
  const fields = redactLogFields(options.fields ?? {});
  for (const [key, value] of Object.entries(fields)) {
    if (!RESERVED_FIELDS.has(key) && value !== undefined) line[key] = value;
  }
  return line;
}

/** True for `1`, `true`, `yes` or `on` (any case), as pydantic reads a bool. */
export function envFlag(value: string | undefined): boolean {
  return ["1", "true", "yes", "on"].includes((value ?? "").trim().toLowerCase());
}
