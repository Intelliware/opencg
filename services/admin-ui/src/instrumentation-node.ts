// Node-only startup checks, loaded from instrumentation.ts. Refuses unsafe
// configuration (design D1, D12) and warns when the UI runs unauthenticated.
// Log lines are JSON on stderr (src/lib/log.ts); with log export on they also
// go to the collector.
import { authMode, keycloakOnlyWarning, startupProblems } from "./lib/auth/config";
import { log } from "./lib/log";
import { installLogExport } from "./lib/log-export";

const problems = startupProblems();
if (problems.length > 0) {
  for (const problem of problems) log("critical", `refusing to start: ${problem}`);
  // A thrown error is only logged and the server keeps serving; exit so no
  // deployment silently runs with unsafe configuration.
  process.exit(1);
}
installLogExport();
const keycloakWarning = keycloakOnlyWarning();
if (keycloakWarning) log("warning", keycloakWarning);
if (authMode() === "none") {
  log(
    "warning",
    "OPENCG__AUTH__MODE=none — the admin UI is UNAUTHENTICATED " +
      "(delete, ingest and graph-edit actions are open). Keep it on loopback, or set " +
      "OPENCG__AUTH__MODE=oidc before exposing it.",
  );
}
log("info", "admin UI started", {
  auth_mode: authMode(),
  environment: (process.env.OPENCG__ENVIRONMENT ?? "").trim() || "production",
});
