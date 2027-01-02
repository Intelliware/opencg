#!/usr/bin/env bash
# Prove that `make smoke-obs` fails when the observability config is broken,
# and passes again once the clean overlay config is restored.
#
# Fault cases live in tests/smoke/faults/cases.tsv. Each case runs with
# SMOKE_COMPOSE_EXTRA=<override> and SMOKE_OBS_WAIT_SECONDS=${OBS_NEGATIVE_WAIT_SECONDS:-60},
# logs to tests/smoke/.obs-negative/<case>.log, and passes only when the smoke
# exits non-zero with both the targeted failure text and the earlier pass text.
#
# Test hooks (no Docker needed):
#   OBS_NEGATIVE_DRY_RUN=1          print cases and exit 0 without touching Docker
#   OBS_NEGATIVE_SMOKE_CMD="..."    replace `make smoke-obs`
#   OBS_NEGATIVE_RESTORE_CMD="..."  replace the clean compose restore
# shellcheck disable=SC2031 # restore_stack's subshell sources lib.sh, which sets ROOT to the same path
set -euo pipefail

ROOT="${OPENCG_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
CASES_FILE="${OBS_NEGATIVE_CASES_FILE:-$ROOT/tests/smoke/faults/cases.tsv}"
LOG_DIR="${OBS_NEGATIVE_LOG_DIR:-$ROOT/tests/smoke/.obs-negative}"
SMOKE_CMD="${OBS_NEGATIVE_SMOKE_CMD:-make smoke-obs}"
WAIT_SECONDS="${OBS_NEGATIVE_WAIT_SECONDS:-60}"

if [ ! -f "$CASES_FILE" ]; then
  printf '✗ cases file not found: %s\n' "$CASES_FILE" >&2
  exit 1
fi

CASE_NAMES=()
CASE_OVERRIDES=()
CASE_FAIL_PATTERNS=()
CASE_PASS_TEXTS=()

while IFS=$'\t' read -r name override fail_pattern pass_text || [ -n "${name:-}" ]; do
  case "$name" in
    ""|"#"*) continue ;;
  esac
  if [ -z "${override:-}" ] || [ -z "${fail_pattern:-}" ] || [ -z "${pass_text:-}" ]; then
    printf '✗ malformed row in %s: %s\n' "$CASES_FILE" "$name" >&2
    exit 1
  fi
  override_path="$override"
  case "$override_path" in
    /*) ;;
    *)  override_path="$ROOT/$override_path" ;;
  esac
  if [ ! -f "$override_path" ]; then
    printf '✗ override file not found for case %s: %s\n' "$name" "$override_path" >&2
    exit 1
  fi
  CASE_NAMES+=("$name")
  CASE_OVERRIDES+=("$override")
  CASE_FAIL_PATTERNS+=("$fail_pattern")
  CASE_PASS_TEXTS+=("$pass_text")
done <"$CASES_FILE"

if [ "${#CASE_NAMES[@]}" -eq 0 ]; then
  printf '✗ no cases found in %s\n' "$CASES_FILE" >&2
  exit 1
fi

if [ "${OBS_NEGATIVE_DRY_RUN:-0}" = "1" ]; then
  printf 'Observability negative-check dry run (%s cases):\n' "${#CASE_NAMES[@]}"
  for i in "${!CASE_NAMES[@]}"; do
    printf '  case=%s override=%s expect_fail=%s expect_pass=%s\n' \
      "${CASE_NAMES[$i]}" "${CASE_OVERRIDES[$i]}" "${CASE_FAIL_PATTERNS[$i]}" "${CASE_PASS_TEXTS[$i]}"
  done
  printf '  final=clean override=none\n'
  exit 0
fi

RESTORED=0
ACTIVE_PID=""
# shellcheck disable=SC2329 # run by the EXIT trap
restore_stack() {
  local status=$?
  if [ -n "$ACTIVE_PID" ]; then
    kill "$ACTIVE_PID" >/dev/null 2>&1 || true
    wait "$ACTIVE_PID" >/dev/null 2>&1 || true
    ACTIVE_PID=""
  fi
  if [ "$RESTORED" -eq 1 ]; then
    exit "$status"
  fi
  RESTORED=1
  printf '\nRestoring clean observability config...\n'
  if [ -n "${OBS_NEGATIVE_RESTORE_CMD:-}" ]; then
    if ! (cd "$ROOT" && bash -c "$OBS_NEGATIVE_RESTORE_CMD") </dev/null; then
      printf '✗ restore command failed\n' >&2
      status=1
    fi
  else
    if ! (
      unset SMOKE_COMPOSE_EXTRA
      SMOKE_OBS=1
      # shellcheck source=tests/smoke/lib.sh
      source "$ROOT/tests/smoke/lib.sh"
      # The services too: the loki-log-export-off case changes their environment.
      "${COMPOSE[@]}" up -d --wait otel-collector prometheus pipeline ingestion mcp-server admin-ui
    ) </dev/null; then
      printf '✗ failed to restore the collector, Prometheus and the openCG services\n' >&2
      status=1
    fi
  fi
  exit "$status"
}

trap restore_stack EXIT
trap 'exit 130' INT TERM

print_tail() {
  local log_file="$1"
  printf '%s\n' "--- last 20 lines of $log_file ---" >&2
  tail -n 20 "$log_file" >&2 || true
  printf '%s\n' "--- end ---" >&2
}

mkdir -p "$LOG_DIR"
failed=0

for i in "${!CASE_NAMES[@]}"; do
  name="${CASE_NAMES[$i]}"
  override="${CASE_OVERRIDES[$i]}"
  fail_pattern="${CASE_FAIL_PATTERNS[$i]}"
  pass_text="${CASE_PASS_TEXTS[$i]}"
  log_file="$LOG_DIR/${name}.log"

  printf '▌ Running fault case: %s (%s)\n' "$name" "$override"
  set +e
  (
    cd "$ROOT"
    SMOKE_COMPOSE_EXTRA="$override" \
    SMOKE_OBS_WAIT_SECONDS="$WAIT_SECONDS" \
    OBS_NEGATIVE_CASE="$name" \
    exec bash -c "$SMOKE_CMD"
  ) </dev/null >"$log_file" 2>&1 &
  ACTIVE_PID=$!
  wait "$ACTIVE_PID"
  rc=$?
  ACTIVE_PID=""
  set -e

  if [ "$rc" -eq 0 ]; then
    printf '✗ %s: unexpectedly green (see %s)\n' "$name" "$log_file" >&2
    print_tail "$log_file"
    failed=1
  elif grep -Eq -- "$fail_pattern" "$log_file" && grep -Fq -- "$pass_text" "$log_file"; then
    printf '✓ %s: red as expected\n' "$name"
  else
    printf '✗ %s: red for the wrong reason (exit %s; see %s)\n' "$name" "$rc" "$log_file" >&2
    print_tail "$log_file"
    failed=1
  fi
done

clean_log="$LOG_DIR/clean.log"
printf '▌ Running clean observability smoke...\n'
set +e
(
  cd "$ROOT"
  unset SMOKE_COMPOSE_EXTRA
  OBS_NEGATIVE_CASE="clean" \
  exec bash -c "$SMOKE_CMD"
) </dev/null >"$clean_log" 2>&1 &
ACTIVE_PID=$!
wait "$ACTIVE_PID"
clean_rc=$?
ACTIVE_PID=""
set -e

if [ "$clean_rc" -eq 0 ]; then
  printf '✓ clean: green as expected\n'
else
  printf '✗ clean: failed (exit %s; see %s)\n' "$clean_rc" "$clean_log" >&2
  print_tail "$clean_log"
  failed=1
fi

exit "$failed"
