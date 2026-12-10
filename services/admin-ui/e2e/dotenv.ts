// A copy of the env-file parser in scripts/keycloak-env.sh (_kenv_run), which
// follows Compose's rules. Both are tested against values Docker Compose itself
// resolved: scripts/tests/fixtures/compose-env-cases.json (e2e/dotenv.unit.ts here).
//   - `NAME=value` or `NAME: value`, an optional `export `, whitespace around the
//     name and the separator, `#` comment lines, a trailing CR, a UTF-8 byte
//     order mark before the first line; the last assignment wins;
//   - a bare `NAME` takes the value NAME already has (environment first, then
//     earlier assignments), and assigns nothing if it has none;
//   - unquoted: an inline comment starting at a space followed by `#` (not a
//     tab) and trailing whitespace are dropped;
//   - "...": \" \\ \n \t \r \a \b \f \v \$ and \0NNN (octal) are unescaped
//     (others kept; \0 before anything but three octal digits drops the 0); may
//     span lines;
//   - '...': only \' is unescaped, nothing is interpolated; may span lines;
//   - unquoted and "..." values are interpolated: $$ is a `$`; $NAME, ${NAME},
//     ${NAME:-w}, ${NAME-w}, ${NAME:+w}, ${NAME+w} (nested), ${NAME:?w} and
//     ${NAME?w}, looking up the environment first, then earlier assignments;
//   - unterminated quotes or templates, a missing required variable, a name with
//     a space and a name with ASCII punctuation other than `_ . - [ ]` throw an
//     EnvFileError, which never contains a value.
import { readFileSync } from "node:fs";
import path from "node:path";

type Env = Record<string, string | undefined>;

export class EnvFileError extends Error {
  constructor(
    readonly line: number,
    readonly variable: string,
    readonly problem: string,
  ) {
    super(`line ${line}${variable ? ` (${variable})` : ""} has ${problem}`);
  }
}

const ESCAPED_DOLLAR = "\u0001";
const DQ_ESCAPES: Record<string, string> = {
  n: "\n",
  t: "\t",
  r: "\r",
  a: "\u0007",
  b: "\b",
  f: "\f",
  v: "\v",
  '"': '"',
  "\\": "\\",
  $: ESCAPED_DOLLAR,
};

class TemplateError extends Error {}

/** An own property only: `constructor` or `__proto__` must not come from Object.prototype. */
function own(map: Env, name: string): string | undefined {
  return Object.hasOwn(map, name) ? map[name] : undefined;
}

/** False to skip NAME (non-ASCII, which Compose accepts as a letter); throws where Compose fails. */
function isName(name: string, line: number): boolean {
  if (/[ \t]/.test(name)) throw new EnvFileError(line, "", "a name with a space");
  if (/^[A-Za-z0-9_.[\]-]+$/.test(name)) return true;
  if (/[!"#$%&'()*+,\/;<>?@\\^`{|}~]/.test(name)) throw new EnvFileError(line, "", "an invalid name");
  return false;
}

function interpolate(s: string, lookup: (name: string) => string | undefined): string {
  let out = "";
  let i = 0;
  while (i < s.length) {
    const c = s[i];
    if (c !== "$" || i === s.length - 1) {
      out += c;
      i++;
      continue;
    }
    if (s[i + 1] === "{") {
      let depth = 1;
      let j = i + 2;
      for (; j < s.length; j++) {
        if (s.startsWith("${", j)) {
          depth++;
          j++;
          continue;
        }
        if (s[j] === "}" && --depth === 0) break;
      }
      if (depth > 0) throw new TemplateError("an unterminated ${...}");
      const inner = s.slice(i + 2, j);
      const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(inner);
      if (!m) throw new TemplateError("an invalid ${...}");
      const name = m[0];
      const rest = inner.slice(name.length);
      const val = lookup(name);
      const def = val !== undefined;
      const v = val ?? "";
      if (rest === "") out += v;
      else {
        const op = rest[0] === ":" ? rest.slice(0, 2) : rest[0];
        const word = rest.slice(op.length);
        if (op === ":-") out += def && v !== "" ? v : interpolate(word, lookup);
        else if (op === "-") out += def ? v : interpolate(word, lookup);
        else if (op === ":+") out += def && v !== "" ? interpolate(word, lookup) : "";
        else if (op === "+") out += def ? interpolate(word, lookup) : "";
        else if (op === ":?" || op === "?") {
          if (!def || (op === ":?" && v === "")) throw new TemplateError("a required variable that is not set");
          out += v;
        } else throw new TemplateError("an invalid ${...}");
      }
      i = j + 1;
      continue;
    }
    const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(s.slice(i + 1));
    if (m) {
      out += lookup(m[0]) ?? "";
      i += 1 + m[0].length;
      continue;
    }
    out += "$";
    i++;
  }
  return out;
}

/**
 * The assignments in TEXT. EARLIER holds the variables of env files Compose reads
 * before this one, which interpolation can see; ENV wins over both.
 */
export function parseEnvFile(
  text: string,
  env: Env = process.env,
  earlier: Record<string, string> = {},
): Record<string, string> {
  const vars: Record<string, string> = Object.assign(Object.create(null), earlier);
  const values: Record<string, string> = Object.create(null);
  const lookup = (name: string) => own(env, name) ?? own(vars, name);
  const lines = text.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  if (lines.length > 0) lines[0] = lines[0].replace(/^\uFEFF/, "");
  let k = 0;
  while (k < lines.length) {
    const start = k + 1;
    let line = lines[k++].replace(/\r$/, "");
    if (/^[ \t]*(#|$)/.test(line)) continue;
    line = line.replace(/^[ \t]+/, "").replace(/^export[ \t]+/, "");
    const e = line.indexOf("=");
    const c = line.indexOf(":");
    const sep = e >= 0 && (c < 0 || e < c) ? e : c;
    if (sep < 0) {
      const bare = line.replace(/[ \t]+$/, "");
      if (!isName(bare, start)) continue;
      const inherited = lookup(bare);
      if (inherited !== undefined) vars[bare] = values[bare] = inherited;
      continue;
    }
    const name = line.slice(0, sep).replace(/[ \t]+$/, "");
    if (!isName(name, start)) continue;
    const v = line.slice(sep + 1).replace(/^[ \t]+/, "");
    const q = v[0];
    let value: string;
    try {
      if (q === '"' || q === "'") {
        let body = v.slice(1);
        let out = "";
        for (;;) {
          let closed = false;
          for (let i = 0; i < body.length; i++) {
            const ch = body[i];
            if (ch === "\\" && i < body.length - 1) {
              const nx = body[++i];
              if (q === "'") out += nx === "'" ? "'" : `\\${nx}`;
              else if (Object.hasOwn(DQ_ESCAPES, nx)) out += DQ_ESCAPES[nx];
              else if (nx === "0") {
                const d = /^[0-9]{0,3}/.exec(body.slice(i + 1))?.[0] ?? "";
                i += d.length;
                const code = parseInt(d, 8);
                out += /^[0-7]{3}$/.test(d) && code > 0 && code < 256 ? String.fromCharCode(code) : `\\${d}`;
              } else out += `\\${nx}`;
              continue;
            }
            if (ch === q) {
              closed = true;
              break;
            }
            if (q === '"' && ch === "$" && body[i + 1] === "$") {
              out += ESCAPED_DOLLAR;
              i++;
              continue;
            }
            out += ch;
          }
          if (closed) break;
          if (k >= lines.length) throw new EnvFileError(start, name, "a quoted value that is never closed");
          out += "\n";
          body = lines[k++].replace(/\r$/, "");
        }
        value = q === '"' ? interpolate(out, lookup) : out;
      } else {
        const comment = v.indexOf(" #");
        const raw = (comment >= 0 ? v.slice(0, comment) : v).replace(/[ \t\r\v\f]+$/, "");
        value = interpolate(raw.replaceAll("$$", ESCAPED_DOLLAR), lookup);
      }
    } catch (err) {
      if (err instanceof TemplateError) throw new EnvFileError(start, name, err.message);
      throw err;
    }
    value = value.replaceAll(ESCAPED_DOLLAR, "$");
    vars[name] = value;
    values[name] = value;
  }
  return values;
}

/** The assignments in FILE, or {} if it is missing. A file Compose can't read throws. */
export function readEnvFile(
  file: string,
  env: Env = process.env,
  earlier: Record<string, string> = {},
): Record<string, string> {
  let text: string;
  try {
    text = readFileSync(file, "utf8");
  } catch {
    return Object.create(null);
  }
  try {
    return parseEnvFile(text, env, earlier);
  } catch (err) {
    if (err instanceof EnvFileError) throw new Error(`${path.basename(file)}: ${err.message}`);
    throw err;
  }
}

/**
 * A setting lookup for the checkout at ROOT: ENV first, then ROOT/.env.keycloak
 * (read after .env, as Compose does), then ROOT/.env, then the fallback; an empty
 * value falls through. `.env` is read once; `.env.keycloak` on every call, because
 * on a fresh clone e2e global setup reads settings before `fixture("up")` creates it.
 */
export function settingFrom(root: string, env: Env = process.env): (key: string, fallback?: string) => string {
  const fromEnvFile = readEnvFile(path.join(root, ".env"), env);
  return (key, fallback = "") =>
    own(env, key) || readEnvFile(path.join(root, ".env.keycloak"), env, fromEnvFile)[key] || fromEnvFile[key] || fallback;
}
