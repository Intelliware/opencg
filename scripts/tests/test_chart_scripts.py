"""Decision-logic tests for the chart's schema Job and `helm test` scripts, with stubs.

No database and no network: a fake `psql` and a fake `curl` sit first on PATH.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
FILES = SCRIPTS.parent / "deploy" / "helm" / "opencg" / "files" / "scripts"
ISSUER = "https://idp.example.com/realms/opencg"
MCP = "http://opencg-mcp-server:8080"


def _stub(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


FAKE_PSQL = """#!/bin/sh
# Prints the recorded rows for the select, saves the session SQL given with `-f -`.
while [ $# -gt 0 ]; do
  case "$1" in
    -c) case "$2" in *"select name, sha256"*) cat "$RECORDED";; esac; shift;;
    -f) cat > "$SESSION"; shift;;
  esac
  shift
done
"""


def run_schema(tmp_path: Path, files: dict[str, str], recorded: dict[str, str]):
    init = tmp_path / "init"
    init.mkdir()
    for name, text in files.items():
        (init / name).write_text(text)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _stub(bin_ / "psql", FAKE_PSQL)
    (tmp_path / "recorded").write_text("".join(f"{n} {s}\n" for n, s in recorded.items()))
    env = {
        **os.environ,
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "INIT_DIR": str(init),
        "RECORDED": str(tmp_path / "recorded"),
        "SESSION": str(tmp_path / "session.sql"),
        "OPENCG__POSTGRES__URL": "postgres://u:topsecret@h/db",
    }
    r = subprocess.run(
        ["sh", str(FILES / "schema-apply.sh")], env=env, capture_output=True, text=True, check=False
    )
    session = (tmp_path / "session.sql").read_text() if (tmp_path / "session.sql").exists() else ""
    return r, session


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_upgrade_applies_only_the_new_file(tmp_path):
    files = {"010_a.sql": "select 1;", "080_b.sql": "select 2;", "090_grants.sql": "select 3;"}
    recorded = {n: sha(t) for n, t in files.items() if not n.startswith("090")}
    r, session = run_schema(tmp_path, files, recorded)
    assert r.returncode == 0, r.stderr
    assert "skip 010_a.sql" in r.stdout and "skip 080_b.sql" in r.stdout
    assert "apply 090_grants.sql" in r.stdout
    assert "090_grants.sql" in session and "010_a.sql" not in session
    assert "pg_advisory_lock" in session and "begin;" in session and "commit;" in session
    assert "topsecret" not in r.stdout + r.stderr


def test_edited_file_fails_naming_it_and_applies_nothing(tmp_path):
    files = {"010_a.sql": "select 1;", "020_b.sql": "select 2;"}
    recorded = {"010_a.sql": sha("select 1;"), "020_b.sql": sha("OLD CONTENT")}
    r, session = run_schema(tmp_path, files, recorded)
    assert r.returncode == 1
    assert "FAIL 020_b.sql" in r.stdout
    assert session == ""


def test_shell_files_are_skipped(tmp_path):
    r, session = run_schema(tmp_path, {"010_a.sql": "select 1;", "015_keycloak_db.sh": "x"}, {})
    assert r.returncode == 0 and "keycloak" not in r.stdout + session


FAKE_CURL = f"""#!{sys.executable}
import json, os, sys
a = sys.argv[1:]
url, method, out, wfmt = a[-1], "GET", None, None
for i, x in enumerate(a):
    if x == "-X": method = a[i + 1]
    if x == "-o": out = a[i + 1]
    if x == "-w": wfmt = a[i + 1]
open(os.environ["CALLS"], "a").write(f"{{method}} {{url}}\\n")
code, body = json.loads(os.environ["ROUTES"]).get(f"{{method}} {{url}}", [404, ""])
if out and out != "/dev/null":
    open(out, "w").write(body)
if wfmt:
    sys.stdout.write(str(code))
"""


def run_registration(tmp_path: Path, routes: dict):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _stub(bin_ / "curl", FAKE_CURL)
    env = {
        **os.environ,
        "PATH": f"{bin_}:{os.environ['PATH']}",
        "ISSUER": ISSUER,
        "MCP_URL": MCP,
        "ROUTES": json.dumps(routes),
        "CALLS": str(tmp_path / "calls"),
    }
    r = subprocess.run(
        ["sh", str(FILES / "registration-test.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    calls = (tmp_path / "calls").read_text().splitlines() if (tmp_path / "calls").exists() else []
    return r, calls


def base_routes(reg: str | None, reg_code=401, reg_body=""):
    disc = {"issuer": ISSUER}
    routes = {
        f"GET {ISSUER}/.well-known/openid-configuration": [
            200,
            json.dumps({**disc, **({"registration_endpoint": reg} if reg else {})}),
        ],
        f"GET {MCP}/healthz": [200, "ok"],
        f"GET {MCP}/.well-known/oauth-protected-resource": [
            200,
            json.dumps({"authorization_servers": [ISSUER]}),
        ],
    }
    if reg:
        routes[f"POST {reg}"] = [reg_code, reg_body]
    return routes


def test_locked_down_issuer_passes(tmp_path):
    reg = f"{ISSUER}/clients"
    r, _ = run_registration(tmp_path, base_routes(reg, 401))
    assert r.returncode == 0, r.stdout
    assert "ok anonymous registration refused (status 401)" in r.stdout


def test_open_registration_fails_and_deletes_the_client(tmp_path):
    reg = f"{ISSUER}/clients"
    body = json.dumps(
        {"registration_client_uri": f"{reg}/abc", "registration_access_token": "tok-123"}
    )
    routes = base_routes(reg, 201, body)
    routes[f"DELETE {reg}/abc"] = [204, ""]
    r, calls = run_registration(tmp_path, routes)
    assert r.returncode == 1
    assert "FAIL anonymous registration accepted" in r.stdout and "status 201" in r.stdout
    assert f"DELETE {reg}/abc" in calls
    assert "tok-123" not in r.stdout


def test_wrong_metadata_fails(tmp_path):
    routes = base_routes(None)
    routes[f"GET {MCP}/.well-known/oauth-protected-resource"] = [
        200,
        json.dumps({"authorization_servers": [ISSUER, "https://other.example.com"]}),
    ]
    r, _ = run_registration(tmp_path, routes)
    assert r.returncode == 1 and "authorization_servers is not exactly oidc.issuer" in r.stdout


def test_issuer_mismatch_fails(tmp_path):
    routes = base_routes(None)
    routes[f"GET {ISSUER}/.well-known/openid-configuration"] = [
        200,
        json.dumps({"issuer": "https://evil.example.com"}),
    ]
    r, _ = run_registration(tmp_path, routes)
    assert r.returncode == 1 and "issuer differs" in r.stdout
