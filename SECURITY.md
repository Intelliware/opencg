# Security policy

## Reporting a vulnerability

**Please do not open a public issue, pull request or discussion for a security problem.**

Report it privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability** ([direct link](https://github.com/Intelliware/opencg/security/advisories/new)). The report is visible only to the maintainers, and we can work on a fix with you in a private advisory before anything is published. If you can't use GitHub, email [opensource@electricmind.com](mailto:opensource@electricmind.com) instead.

Please include:

- the affected component (MCP server, pipeline, ingestion, admin UI, compose configuration) and the commit or version;
- the steps to reproduce, or a proof of concept;
- the impact as you understand it, for example what an attacker can read, change or reach.

We will acknowledge the report, keep you updated while we investigate, and credit you in the advisory unless you prefer otherwise.

## Supported versions

openCG is pre-1.0. Security fixes land on `main` and in the next release; older releases are not patched.

## Deployment model and known stopgaps

openCG v0 is built to run on a single trusted machine, or a trusted private network, by one operator or a small team. It is **not** hardened for direct internet exposure. Every published port binds to `127.0.0.1` by default (`OPENCG__BIND_ADDRESS`), and the shipped `.env.example` values are for local use only.

These are known, deliberate stopgaps. Reports that only restate them are welcome as discussion but are not vulnerabilities:

| Area | Current behaviour | Planned replacement |
|---|---|---|
| **`none` auth mode (the default)** | Every request runs as the stub identity set in the environment (`OPENCG__IDENTITY__*`, default `local-dev` / `admin,reader` / `default`), and the admin UI shows an "Unauthenticated mode" banner. Services refuse to start in this mode unless `OPENCG__BIND_ADDRESS` is a loopback address. OPA policy still applies. | Use `OPENCG__AUTH__MODE=oidc` with your identity provider for anything shared (see `docs/OPERATIONS.md`). |
| **Bundled Keycloak** | For local, smoke, e2e and CI use. `.env.keycloak.example` ships public `dev-only-…` passwords and client secrets, and dev users are imported in `dev`/`test`. Its secrets live in `.env.keycloak`, which reaches Keycloak and (the database password only) Postgres, never an openCG service. Anonymous client registration is on only in realms imported for `dev`/`test`, and only for local redirect URIs; elsewhere administrators register MCP clients. | Change every value in `.env.keycloak` before Keycloak is reachable from a network, or use your own IdP. A `staging`/`production` realm imported by an older version still allows anonymous registration: run `make idp-restrict-registration` and delete the unexpected clients it lists (`docs/OPERATIONS.md`, "Turning off registration in an existing realm"). |
| **API keys** | Named static keys (`ock_…`) and the legacy `OPENCG__MCP__HTTP_TOKEN` are accepted **only** when `OPENCG__ENVIRONMENT=dev`; outside `dev` the services refuse to start if any are configured. | Client-credentials tokens from your IdP. |
| **Entitlement scope** | OPA decides retrieval candidates, every API action, and each graph concept and edge by the documents behind it (`docs/ARCHITECTURE.md`, "Who sees which graph items"). Source-system permissions are not inherited. A graph built before the concept-source record exists shows names only until re-extracted (`docs/OPERATIONS.md`). | Source-system permission sync in follow-up changes. |
| **Multi-tenancy** | One deployment can serve several tenants (`OPENCG__TENANCY__TENANTS`). Each request runs in the tenant named by the token's tenant claim; queries, vector searches, database keys and the policy all enforce it, and another tenant's items answer as missing ([`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md#the-tenant-boundary)). Tenants share the machine, the models and the relationship vocabulary; this is a logical boundary, not separate infrastructure. | Per-tenant encryption keys or separate deployments for hostile tenants. |
| **Ingestion URL guard** | "Run now" accepts `https`, `ssh`, `git` and `user@host:path` URLs that resolve to public addresses, plus local paths under `OPENCG__INGESTION__GIT__LOCAL_ROOTS`. DNS is checked when the URL is submitted, so DNS rebinding between the check and the clone is not covered. The ingestion CLI is operator-driven and unrestricted. | Network-level egress policy. |
| **Transport security** | Services speak plain HTTP inside the compose network and on loopback. | Terminate TLS at a reverse proxy before exposing anything. |
| **Default credentials** | `.env.example` ships the Postgres password `opencg`, and `.env.keycloak.example` the dev-only Keycloak values. | Change them in `.env` and `.env.keycloak` before any shared use. |

## Dependency advisories

CI fails a pull request that introduces a high or critical advisory (`dependency-review`), and Dependabot raises updates weekly. Fixes for transitive npm packages are pinned with `pnpm.overrides` in the root `package.json`. As of 2026-12-10 these advisories remain; the table says which ship in an image:

| Package | Severity | Advisory | Why it remains |
|---|---|---|---|
| `ws` 8.18.1, bundled inside `vite` 6.4.6 (Storybook's dev server) | high | [GHSA-37g9-w4hg-h9qr](https://github.com/advisories/GHSA-37g9-w4hg-h9qr) | Development only. The `ws` override can't reach a copy compiled into Vite's own files, and no Vite 6 release has the fix. Storybook 8.6 accepts Vite 6 at most, so this clears with a Storybook upgrade that allows a newer Vite. |
| `ws` 8.21.0, bundled inside `playwright-core` 1.65 (admin UI end-to-end tests) | high | [GHSA-37g9-w4hg-h9qr](https://github.com/advisories/GHSA-37g9-w4hg-h9qr) | Development only. The `ws` override can't reach Playwright's bundled copy, and 1.65.2, the latest release, still bundles 8.21.0. This clears with the first Playwright release that bundles `ws` 8.23.0 or later. |

`pnpm audit` and Dependabot read only `pnpm-lock.yaml`, so they don't report the bundled `ws` copies. Check the version a parent bundles when you upgrade it.
