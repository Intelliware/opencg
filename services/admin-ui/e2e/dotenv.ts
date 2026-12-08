// A copy of the env-file parser in scripts/keycloak-env.sh (_kenv_run), which
// follows Compose's rules. Both are tested against values Docker Compose itself
// resolved: scripts/tests/fixtures/compose-env-cases.json (e2e/dotenv.unit.ts here).
//   - `NAME=value` or `NAME: value`, an optional `export `, whitespace around the
//     name and the separator, `#` comment lines, a trailing CR; the last
//     assignment wins;
//   - unquoted: an inline ` #` comment and surrounding whitespace are dropped;
//   - "...": \" \\ \n \t \r and \$ are unescaped (others kept); may span lines;
//   - '...': only \' is unescaped, nothing is interpolated; may span lines;
//   - unquoted and "..." values are interpolated: $$ is a `$`; $NAME, ${NAME},
//     ${NAME:-w}, ${NAME-w}, ${NAME:+w}, ${NAME+w} (nested), ${NAME:?w} and
//     ${NAME?w}, looking up the environment first, then earlier assignments;
//   - unterminated quotes or templates, a missing required variable and a name
//     with a space throw an EnvFileError, which never contains a value.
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

class TemplateError extends Error {}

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
  const vars: Record<string, string> = { ...earlier };
  const values: Record<string, string> = {};
  const lookup = (name: string) => (env[name] !== undefined ? env[name] : vars[name]);
  const lines = text.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  let k = 0;
  while (k < lines.length) {
    const start = k + 1;
    let line = lines[k++].replace(/\r$/, "");
    if (/^[ \t]*(#|$)/.test(line)) continue;
    line = line.replace(/^[ \t]+/, "").replace(/^export[ \t]+/, "");
    const e = line.indexOf("=");
    const c = line.indexOf(":");
    const sep = e >= 0 && (c < 0 || e < c) ? e : c;
    if (sep < 0) continue;
    const name = line.slice(0, sep).replace(/[ \t]+$/, "");
    if (/[ \t]/.test(name)) throw new EnvFileError(start, "", "a name with a space");
    if (!/^[A-Za-z0-9_.-]+$/.test(name)) continue;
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
              else if (nx === "n") out += "\n";
              else if (nx === "t") out += "\t";
              else if (nx === "r") out += "\r";
              else if (nx === '"' || nx === "\\") out += nx;
              else if (nx === "$") out += ESCAPED_DOLLAR;
              else out += `\\${nx}`;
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
        const comment = /[ \t]#/.exec(v);
        const raw = (comment ? v.slice(0, comment.index) : v).replace(/[ \t]+$/, "");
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
    return {};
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
    env[key] || readEnvFile(path.join(root, ".env.keycloak"), env, fromEnvFile)[key] || fromEnvFile[key] || fallback;
}
