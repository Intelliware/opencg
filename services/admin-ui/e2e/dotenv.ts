// A copy of the env-file parser in scripts/keycloak-env.sh (kenv_get), which
// follows Compose's rules (split-keycloak-env, design phase 0b): `export ` prefix,
// whitespace around the name and `=`, `#` comment lines, a trailing CR, one layer
// of "..." (with \" and \\ unescaped) or '...' quotes, an inline ` #` comment after
// an unquoted value, surrounding whitespace on an unquoted value trimmed; the last
// assignment wins. e2e/dotenv.unit.ts tests it against the same cases.
import { readFileSync } from "node:fs";
import path from "node:path";

export function parseEnvFile(text: string): Record<string, string> {
  const values: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    let line = raw.replace(/\r$/, "");
    if (/^[ \t]*(#|$)/.test(line)) continue;
    line = line.replace(/^[ \t]+/, "").replace(/^export[ \t]+/, "");
    const eq = line.indexOf("=");
    if (eq < 0) continue;
    const name = line.slice(0, eq).replace(/[ \t]+$/, "");
    if (!/^[A-Za-z_][A-Za-z0-9_.]*$/.test(name)) continue;
    let value = line.slice(eq + 1).replace(/^[ \t]+/, "");
    if (value.startsWith('"')) {
      let out = "";
      for (let i = 1; i < value.length; i++) {
        const c = value[i];
        const next = value[i + 1];
        if (c === "\\" && (next === '"' || next === "\\")) {
          out += next;
          i++;
          continue;
        }
        if (c === '"') break;
        out += c;
      }
      value = out;
    } else if (value.startsWith("'")) {
      const end = value.indexOf("'", 1);
      value = end > 0 ? value.slice(1, end) : value.slice(1);
    } else {
      const comment = /[ \t]#/.exec(value);
      if (comment) value = value.slice(0, comment.index);
      value = value.replace(/[ \t]+$/, "");
    }
    values[name] = value;
  }
  return values;
}

/** The assignments in FILE, or {} if it is missing. */
export function readEnvFile(file: string): Record<string, string> {
  try {
    return parseEnvFile(readFileSync(file, "utf8"));
  } catch {
    return {};
  }
}

/**
 * A setting lookup for the checkout at ROOT: ENV first, then ROOT/.env.keycloak,
 * then ROOT/.env, then the fallback; an empty value falls through. `.env` is read
 * once; `.env.keycloak` on every call, because on a fresh clone e2e global setup
 * reads settings before `fixture("up")` creates the file.
 */
export function settingFrom(
  root: string,
  env: Record<string, string | undefined> = process.env,
): (key: string, fallback?: string) => string {
  const fromEnvFile = readEnvFile(path.join(root, ".env"));
  return (key, fallback = "") =>
    env[key] || readEnvFile(path.join(root, ".env.keycloak"))[key] || fromEnvFile[key] || fallback;
}
