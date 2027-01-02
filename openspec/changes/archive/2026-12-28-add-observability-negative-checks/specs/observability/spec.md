## ADDED Requirements

### Requirement: Nightly observability negative checks

CI SHALL run `make smoke-obs-negative` in a job named `observability-negative` on the nightly schedule and on manual dispatch only. The job MUST NOT run on pull requests or pushes and MUST NOT be a required status check in the `main` ruleset. On failure it MUST upload each case's smoke log.

#### Scenario: Nightly run

- **WHEN** the nightly schedule triggers CI
- **THEN** the `observability-negative` job runs `make smoke-obs-negative`

#### Scenario: Not on pull requests

- **WHEN** a pull request to `main` triggers CI
- **THEN** the `observability-negative` job is skipped
- **AND** `.github/rulesets/main-branch-protection.json` does not list it under `required_status_checks`
