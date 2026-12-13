// Serves a static directory on 127.0.0.1, for the Storybook accessibility gate:
// node scripts/serve-static.mjs <dir> <port>
import { createReadStream, statSync } from "node:fs";
import { createServer } from "node:http";
import path from "node:path";

const [dir = "storybook-static", port = "6107"] = process.argv.slice(2);
const root = path.resolve(dir);

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
};

function fileFor(urlPath) {
  const resolved = path.resolve(root, `.${decodeURIComponent(urlPath)}`);
  if (resolved !== root && !resolved.startsWith(`${root}${path.sep}`)) return null;
  try {
    const stats = statSync(resolved);
    if (stats.isDirectory()) return fileFor(path.posix.join(urlPath, "index.html"));
    return stats.isFile() ? resolved : null;
  } catch {
    return null;
  }
}

try {
  statSync(path.join(root, "index.json"));
} catch {
  console.error(`${root} has no index.json: run "pnpm build-storybook" first`);
  process.exit(1);
}

createServer((req, res) => {
  const file = fileFor(new URL(req.url ?? "/", "http://localhost").pathname);
  if (!file) {
    res.writeHead(404).end();
    return;
  }
  res.writeHead(200, { "content-type": TYPES[path.extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(res);
}).listen(Number(port), "127.0.0.1", () => console.log(`serving ${root} on http://127.0.0.1:${port}`));
