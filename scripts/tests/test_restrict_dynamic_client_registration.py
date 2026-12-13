"""Anonymous dynamic client registration in the bundled Keycloak
(restrict-dynamic-client-registration): the realm placeholder, what the
entrypoint sets and logs per environment, the one-time remediation script and
the production check's isolation. Everything runs on the host with stubs and
dummy values; the Keycloak behaviour itself is checked by `make idp-prod-check`
and the smoke."""

from __future__ import annotations

import json
import os
import re
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
REALM = REPO / "infra" / "keycloak" / "realm-opencg.json"
ENTRYPOINT = REPO / "infra" / "keycloak" / "entrypoint.sh"
RESTRICT = REPO / "infra" / "keycloak" / "restrict-registration.sh"
PROD_CHECK = REPO / "tests" / "smoke" / "idp-prod-check.sh"
OPERATIONS = REPO / "docs" / "OPERATIONS.md"
POLICY = "org.keycloak.services.clientregistration.policy.ClientRegistrationPolicy"
PLACEHOLDER = "${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}"
# What a fresh import of the committed realm creates in Keycloak 26.8.1 (task 1.1).
EXPECTED_CLIENTS = [
    "account",
    "account-console",
    "admin-cli",
    "broker",
    "opencg-admin-ui",
    "opencg-smoke",
    "opencg-smoke-acme",
    "opencg-smoke-legal",
    "opencg-smoke-prune",
    "opencg-smoke-reader",
    "realm-management",
    "security-admin-console",
]


def executable(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def clean_env(**extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("OPENCG__", "OPENCG_", "KC_", "COMPOSE_", "IDP_", "FAKE_"))
    }
    env.update(extra)
    return env


# --- realm --------------------------------------------------------------------


def policies(sub_type: str) -> list[dict]:
    realm = json.loads(REALM.read_text())
    return [p for p in realm["components"][POLICY] if p["subType"] == sub_type]


def test_anonymous_max_clients_is_the_placeholder() -> None:
    limits = [p for p in policies("anonymous") if p["providerId"] == "max-clients"]
    assert len(limits) == 1
    assert limits[0]["config"]["max-clients"] == [PLACEHOLDER]
    assert REALM.read_text().count(PLACEHOLDER) == 1


def test_other_registration_policies_unchanged() -> None:
    anonymous = {p["providerId"]: p for p in policies("anonymous")}
    assert anonymous["trusted-hosts"]["config"] == {
        "trusted-hosts": ["localhost", "127.0.0.1", "host.docker.internal"],
        "host-sending-registration-request-must-match": ["false"],
        "client-uris-must-match": ["true"],
    }
    assert {"consent-required", "scope", "allowed-client-templates"} <= anonymous.keys()
    assert "max-clients" not in {p["providerId"] for p in policies("authenticated")}


# --- entrypoint ---------------------------------------------------------------

BASE_ENV = {
    "KC_DB_PASSWORD": "x",
    "KC_BOOTSTRAP_ADMIN_PASSWORD": "x",
    "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET": "x",
    "OPENCG__ADMIN_UI__PUBLIC_URL": "http://localhost:3000",
}
DEV_ENV = {
    name: "x"
    for name in (
        "OPENCG__SMOKE__CLIENT_SECRET",
        "OPENCG__SMOKE_READER__CLIENT_SECRET",
        "OPENCG__SMOKE_LEGAL__CLIENT_SECRET",
        "OPENCG__SMOKE_ACME__CLIENT_SECRET",
        "OPENCG__IDP__ALICE_PASSWORD",
        "OPENCG__IDP__BOB_PASSWORD",
        "OPENCG__IDP__CAROL_PASSWORD",
        "OPENCG__IDP__DAVE_PASSWORD",
    )
}


def run_entrypoint(
    tmp_path: Path, environment: str | None, **extra: str
) -> subprocess.CompletedProcess[str]:
    """The entrypoint with its container paths pointed into tmp_path and a fake
    kc.sh that prints what Keycloak would receive."""
    src = tmp_path / "src"
    src.mkdir()
    for name in ("realm-opencg.json", "realm-opencg-dev-users.json"):
        (src / name).write_text((REPO / "infra" / "keycloak" / name).read_text())
    (tmp_path / "uuid").write_text("00000000-0000-4000-8000-000000000000\n")
    executable(
        tmp_path / "kc.sh",
        '#!/bin/bash\necho "kc.sh $*"\n'
        'echo "DCR=${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS-unset}"\n'
        'echo "TEST_CLIENTS=${OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED-unset}"\n',
    )
    script = (
        ENTRYPOINT.read_text()
        .replace("/opt/opencg/keycloak", str(src))
        .replace("/opt/keycloak/data/import", str(tmp_path / "import"))
        .replace("/opt/keycloak/bin/kc.sh", str(tmp_path / "kc.sh"))
        .replace("/proc/sys/kernel/random/uuid", str(tmp_path / "uuid"))
    )
    entrypoint = executable(tmp_path / "entrypoint.sh", script)
    env = clean_env(**BASE_ENV)
    if environment in ("dev", "test"):
        env.update(DEV_ENV)
    if environment is not None:
        env["OPENCG__ENVIRONMENT"] = environment
    env.update(extra)
    return subprocess.run(
        ["bash", str(entrypoint)], env=env, capture_output=True, text=True, check=False
    )


FIRST_IMPORT_NOTE = (
    "(applies on first import only; an existing realm keeps its stored policy, "
    "see docs/OPERATIONS.md)"
)


@pytest.mark.parametrize(
    ("environment", "limit", "setting", "mode"),
    [
        ("dev", "200", "on for local URIs, max 200 clients", "start-dev"),
        ("test", "200", "on for local URIs, max 200 clients", "start-dev"),
        ("staging", "0", "off", "start"),
        ("production", "0", "off", "start"),
        (None, "0", "off", "start"),
        # Empty means unset, as in compose's ${OPENCG__ENVIRONMENT:-production}.
        ("", "0", "off", "start"),
    ],
)
def test_entrypoint_sets_and_logs_registration(
    tmp_path: Path, environment: str | None, limit: str, setting: str, mode: str
) -> None:
    p = run_entrypoint(tmp_path, environment)
    assert p.returncode == 0, p.stderr
    assert f"kc.sh {mode} --import-realm" in p.stdout
    assert f"DCR={limit}" in p.stdout
    assert (
        f"keycloak-entrypoint: realm import sets anonymous client registration {setting} "
        f"{FIRST_IMPORT_NOTE}"
    ) in p.stdout
    assert (tmp_path / "import" / "opencg-realm.json").read_text() == REALM.read_text()


@pytest.mark.parametrize("environment", ["DEV", "Production", "prod", "dev ", " test", "devel"])
def test_entrypoint_refuses_other_spellings(tmp_path: Path, environment: str) -> None:
    p = run_entrypoint(tmp_path, environment, **DEV_ENV)
    assert p.returncode == 1
    assert "OPENCG__ENVIRONMENT must be dev, test, staging or production" in p.stderr
    assert "kc.sh" not in p.stdout
    assert "realm import sets" not in p.stdout
    assert not (tmp_path / "import").exists()


@pytest.mark.parametrize(
    ("environment", "preset", "limit"),
    [("production", "200", "0"), (None, "200", "0"), ("dev", "0", "200")],
)
def test_entrypoint_overrides_a_preset_limit(
    tmp_path: Path, environment: str | None, preset: str, limit: str
) -> None:
    p = run_entrypoint(tmp_path, environment, OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=preset)
    assert p.returncode == 0, p.stderr
    assert f"DCR={limit}" in p.stdout


def test_entrypoint_still_refuses_dev_only_values_in_production(tmp_path: Path) -> None:
    env = clean_env(**BASE_ENV, OPENCG__ENVIRONMENT="production")
    env["KC_BOOTSTRAP_ADMIN_PASSWORD"] = "dev-only-keycloak-admin"
    script = ENTRYPOINT.read_text().replace("/opt/keycloak/data/import", str(tmp_path / "i"))
    script = script.replace("/opt/opencg/keycloak", str(REPO / "infra" / "keycloak"))
    p = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=False)
    assert p.returncode == 1
    assert "KC_BOOTSTRAP_ADMIN_PASSWORD still set" in p.stderr
    assert "realm import sets" not in p.stdout


# --- restrict-registration.sh -------------------------------------------------

FAKE_KCADM = r"""#!/bin/bash
# Fake kcadm.sh: logs argv (and whether KC_CLI_PASSWORD was set) and answers
# from the FAKE_* files, in the CSV and JSON formats Keycloak 26.8.1 prints.
printf 'ARGV %s\n' "$*" >>"$FAKE_DIR/log"
config=""
prev=""
for a in "$@"; do [ "$prev" = --config ] && config="$a"; prev="$a"; done
[ -z "$config" ] || printf 'CONFIG %s\n' "$config" >>"$FAKE_DIR/log"
case "$*" in
  "config credentials"*)
    printf 'KC_CLI_PASSWORD %s\n' "${KC_CLI_PASSWORD-<unset>}" >>"$FAKE_DIR/log"
    [ -n "$config" ] && : >"$config"
    [ -f "$FAKE_DIR/login-fails" ] && { echo "Invalid user credentials [invalid_grant]" >&2; exit 1; }
    exit 0 ;;
  "get components -r opencg --fields id,providerId,subType"*)
    if [ -f "$FAKE_DIR/term-script" ]; then kill -TERM "$PPID"; sleep 0.3; fi
    cat "$FAKE_DIR/components" ;;
  "get components/"*"config(max-clients)"*) cat "$FAKE_DIR/max-clients" ;;
  "update components/"*) [ -f "$FAKE_DIR/update-noop" ] || echo 0 >"$FAKE_DIR/max-clients" ;;
  "get clients -r opencg --fields id,clientId,enabled --format json"*) cat "$FAKE_DIR/clients.json" ;;
  "get users -r opencg -q username="*)
    user="${6#username=}"
    if [ -f "$FAKE_DIR/user-$user.json" ]; then cat "$FAKE_DIR/user-$user.json"; else printf '[ ]'; fi ;;
  "get users -r opencg -q email="*)
    email="${6#email=}"
    if [ -f "$FAKE_DIR/email-$email.json" ]; then cat "$FAKE_DIR/email-$email.json"; else printf '[ ]'; fi ;;
  *) echo "fake kcadm: unexpected $*" >&2; exit 3 ;;
esac
"""

COMPONENTS = """aaae9cbd-0000,hmac-generated,
1fcae0b5-limit,max-clients,anonymous
296ac165-0000,registration-web-origins,anonymous
6657390b-0000,consent-required,anonymous
fe2adbcf-0000,rsa-generated,
"""


def jackson_string(value: str) -> str:
    """A JSON string as kcadm's Jackson printer writes it: control characters
    escaped (uppercase \\uXXXX), everything else, non-ASCII included, raw."""
    short = {"\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f"}
    out = []
    for ch in value:
        if ch in ('"', "\\"):
            out.append("\\" + ch)
        elif ch in short:
            out.append(short[ch])
        elif ord(ch) < 0x20:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def kcadm_json(objects: list[dict[str, object]]) -> str:
    """`kcadm.sh get ... --format json` output: Jackson's pretty printer, with
    no newline after the closing bracket."""
    if not objects:
        return "[ ]"
    rendered = []
    for obj in objects:
        fields = []
        for key, value in obj.items():
            text = (
                ("true" if value else "false")
                if isinstance(value, bool)
                else jackson_string(str(value))
            )
            fields.append(f'  "{key}" : {text}')
        rendered.append(",\n".join(fields))
    return "[ {\n" + "\n}, {\n".join(rendered) + "\n} ]"


def client(name: str, enabled: bool = True, cid: str | None = None) -> dict[str, object]:
    return {
        "id": cid or f"id-{len(name)}-{abs(hash(name)) % 10**8}",
        "clientId": name,
        "enabled": enabled,
    }


def realm_clients(
    *extra: dict[str, object], smoke_enabled: bool = False
) -> list[dict[str, object]]:
    return [
        client(name, enabled=smoke_enabled if name.startswith("opencg-smoke") else True)
        for name in EXPECTED_CLIENTS
    ] + list(extra)


def write_clients(fake: Path, objects: list[dict[str, object]]) -> None:
    (fake / "clients.json").write_text(kcadm_json(objects))


def write_user(fake: Path, username: str, email: str | None) -> None:
    """A user both of the script's lookups (exact username, exact email) find."""
    user: dict[str, object] = {"id": f"uuid-user-{username}", "username": username}
    if email is not None:
        user["email"] = email
    (fake / f"user-{username}.json").write_text(kcadm_json([user]))
    if email is not None:
        (fake / f"email-{email}.json").write_text(kcadm_json([user]))


@pytest.fixture
def fake(tmp_path: Path) -> Path:
    d = tmp_path / "fake"
    d.mkdir()
    executable(d / "kcadm.sh", FAKE_KCADM)
    (d / "components").write_text(COMPONENTS)
    (d / "max-clients").write_text("200\n")
    write_clients(
        d,
        realm_clients(
            client("c002820f-anon", cid="uuid-anon"), client("my-mcp-client", cid="uuid-mine")
        ),
    )
    return d


def run_restrict(fake: Path, **env: str) -> subprocess.CompletedProcess[str]:
    script = RESTRICT.read_text().replace("/opt/keycloak/bin/kcadm.sh", str(fake / "kcadm.sh"))
    e = clean_env(
        FAKE_DIR=str(fake),
        KC_BOOTSTRAP_ADMIN_USERNAME="admin",
        KC_BOOTSTRAP_ADMIN_PASSWORD="bootstrap-pw-7c1e",
        TMPDIR=str(fake),
    )
    e.update(env)
    return subprocess.run(
        ["sh", "-s"], input=script, env=e, capture_output=True, text=True, check=False
    )


def log(fake: Path) -> str:
    return (fake / "log").read_text()


def test_restrict_lowers_the_limit_and_lists_unexpected_clients(fake: Path) -> None:
    p = run_restrict(fake)
    assert p.returncode == 0, p.stderr
    assert "now off in realm 'opencg' (Max Clients Limit 200 -> 0)" in p.stdout
    assert 'update components/1fcae0b5-limit -r opencg -s config.max-clients=["0"]' in log(fake)
    listed = p.stdout.split("did not register on purpose", 1)[1]
    assert re.findall(r"^  (.*)$", listed, re.M) == [
        "c002820f-anon (internal ID uuid-anon)",
        "my-mcp-client (internal ID uuid-mine)",
    ]
    assert "missing" not in p.stdout
    assert p.stderr == ""


HOSTILE = [
    client("account\nbroker", cid="uuid-h1"),
    client("admin-cli\n", cid="uuid-h2"),
    client("\x1b[2K\x1b[1Aaccount", cid="uuid-h3"),
    client("evil\x85x", cid="uuid-h4"),
    client("\u202eaccount", cid="uuid-h5"),
    client("idtest", cid="a\nb"),
    client('account", "x', cid="uuid-h7"),
    client("account\tbroker\x1fx", cid="uuid-h8"),
]


def test_restrict_lists_every_hostile_client_by_internal_id(fake: Path) -> None:
    write_clients(fake, realm_clients(*HOSTILE))
    p = run_restrict(fake)
    assert p.returncode == 0, p.stderr
    listed = re.findall(r"^  (.*) \(internal ID (.*)\)$", p.stdout, re.M)
    assert [cid for _, cid in listed] == [
        "uuid-h1",
        "uuid-h2",
        "uuid-h3",
        "uuid-h4",
        "uuid-h5",
        "a\\nb",
        "uuid-h7",
        "uuid-h8",
    ]
    names = dict((cid, name) for name, cid in listed)
    assert names["uuid-h1"] == "account\\nbroker"
    assert names["uuid-h3"] == "\\u001B[2K\\u001B[1Aaccount"
    assert names["uuid-h4"] == "evil\\xC2\\x85x"
    assert names["uuid-h5"] == "\\xE2\\x80\\xAEaccount"
    assert names["uuid-h8"] == "account\\tbroker\\u001Fx"
    assert "realm holds only" not in p.stdout


def test_restrict_prints_distinct_ids_distinctly(fake: Path) -> None:
    write_clients(
        fake,
        realm_clients(
            client("audit-\u00e9", cid="uuid-e"),
            client("audit-\u00f1", cid="uuid-n"),
            client("audit-\x7f", cid="uuid-del"),
            client("audit-\\xC3\\xA9", cid="uuid-literal"),
            client("audit-\u00e9", cid="caf\u00e9"),
        ),
    )
    p = run_restrict(fake)
    assert p.returncode == 0, p.stderr
    listed = re.findall(r"^  (.*) \(internal ID (.*)\)$", p.stdout, re.M)
    assert listed == [
        ("audit-\\xC3\\xA9", "uuid-e"),
        ("audit-\\xC3\\xB1", "uuid-n"),
        ("audit-\\x7F", "uuid-del"),
        # A literal backslash stays JSON-escaped, so it never reads as \xHH.
        ("audit-\\\\xC3\\\\xA9", "uuid-literal"),
        ("audit-\\xC3\\xA9", "caf\\xC3\\xA9"),
    ]
    assert len(set(listed)) == len(listed)


def test_restrict_prints_only_printable_ascii(fake: Path) -> None:
    write_clients(fake, realm_clients(*HOSTILE))
    p = subprocess.run(
        ["sh", "-s"],
        input=RESTRICT.read_text()
        .replace("/opt/keycloak/bin/kcadm.sh", str(fake / "kcadm.sh"))
        .encode(),
        env=clean_env(
            FAKE_DIR=str(fake),
            KC_BOOTSTRAP_ADMIN_USERNAME="admin",
            KC_BOOTSTRAP_ADMIN_PASSWORD="bootstrap-pw-7c1e",
            TMPDIR=str(fake),
        ),
        capture_output=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr
    for line in (p.stdout + p.stderr).splitlines():
        assert all(0x20 <= b < 0x7F for b in line), line


def test_restrict_reads_the_last_client_without_a_trailing_newline(fake: Path) -> None:
    write_clients(fake, realm_clients(client("last-one", cid="uuid-last")))
    assert not (fake / "clients.json").read_text().endswith("\n")
    p = run_restrict(fake)
    assert "last-one (internal ID uuid-last)" in p.stdout


def test_restrict_fails_when_it_cannot_read_every_client(fake: Path) -> None:
    text = kcadm_json(realm_clients()).replace("\n}, {\n", "\n}, {\n}, {\n", 1)
    (fake / "clients.json").write_text(text)
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "read 12 clients but Keycloak listed 13" in p.stderr


def test_restrict_fails_on_a_client_without_a_clientid(fake: Path) -> None:
    write_clients(fake, [*realm_clients(), {"id": "uuid-x", "enabled": True}])
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "has no internal ID or clientId" in p.stderr


def test_restrict_fails_on_an_unexpected_line(fake: Path) -> None:
    (fake / "clients.json").write_text(
        kcadm_json(realm_clients()).replace('"enabled"', '"weird\x1b"', 1)
    )
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "unexpected line in Keycloak's client list" in p.stderr
    assert "\x1b" not in p.stderr
    assert '"weird\\x1B" : true' in p.stderr


def test_restrict_notes_a_missing_expected_client(fake: Path) -> None:
    write_clients(fake, [c for c in realm_clients() if c["clientId"] != "broker"])
    p = run_restrict(fake)
    assert p.returncode == 0, p.stderr
    assert "note: the expected client broker is missing" in p.stdout


def test_restrict_keeps_passwords_out_of_argv_and_removes_the_config(fake: Path) -> None:
    run_restrict(fake)
    text = log(fake)
    assert "KC_CLI_PASSWORD bootstrap-pw-7c1e" in text
    assert not any(
        "bootstrap-pw-7c1e" in line for line in text.splitlines() if line.startswith("ARGV")
    )
    assert "--server http://localhost:8080 --realm master --user admin" in text
    configs = set(re.findall(r"^CONFIG (.+)$", text, re.M))
    assert len(configs) == 1
    assert not Path(configs.pop()).exists()


def test_restrict_uses_idp_admin_credentials_when_given(fake: Path) -> None:
    run_restrict(fake, IDP_ADMIN_USER="ops-admin", IDP_ADMIN_PASSWORD="ops-pw-41aa")
    text = log(fake)
    assert "--user ops-admin" in text
    assert "KC_CLI_PASSWORD ops-pw-41aa" in text


def test_restrict_never_pairs_idp_admin_user_with_the_bootstrap_password(fake: Path) -> None:
    p = run_restrict(fake, IDP_ADMIN_USER="ops-admin")
    assert p.returncode == 1
    assert "IDP_ADMIN_USER is set but IDP_ADMIN_PASSWORD is empty" in p.stderr
    assert not (fake / "log").exists()


def test_restrict_never_pairs_idp_admin_password_with_the_bootstrap_admin(fake: Path) -> None:
    p = run_restrict(fake, IDP_ADMIN_PASSWORD="ops-pw-41aa")
    assert p.returncode == 1
    assert "IDP_ADMIN_PASSWORD is set but IDP_ADMIN_USER is empty" in p.stderr
    assert not (fake / "log").exists()


def test_restrict_exits_on_a_signal_and_removes_the_admin_token(fake: Path) -> None:
    (fake / "term-script").touch()
    p = run_restrict(fake)
    assert p.returncode == 143
    assert "ARGV update" not in log(fake)
    configs = set(re.findall(r"^CONFIG (.+)$", log(fake), re.M))
    assert configs
    assert not any(Path(c).parent.exists() for c in configs)


@pytest.mark.parametrize(
    ("extra", "forwarded"),
    [
        ({}, False),
        ({"IDP_ADMIN_USER": "ops-admin"}, True),
        ({"IDP_ADMIN_PASSWORD": "ops-pw-41aa"}, True),
    ],
)
def test_make_forwards_idp_admin_variables_by_name(extra: dict[str, str], forwarded: bool) -> None:
    p = subprocess.run(
        ["make", "-n", "-C", str(REPO), "idp-restrict-registration"],
        env=clean_env(**extra),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr
    assert ("-e IDP_ADMIN_USER -e IDP_ADMIN_PASSWORD" in p.stdout) is forwarded
    assert "ops-pw-41aa" not in p.stdout


def test_restrict_is_idempotent(fake: Path) -> None:
    (fake / "max-clients").write_text("0\n")
    p = run_restrict(fake)
    assert p.returncode == 0, p.stderr
    assert "already off" in p.stdout
    assert "ARGV update" not in log(fake)


@pytest.mark.parametrize("count", [0, 2])
def test_restrict_fails_loudly_without_exactly_one_component(fake: Path, count: int) -> None:
    lines = [line for line in COMPONENTS.splitlines() if ",max-clients," not in line]
    lines += ["1fcae0b5-limit,max-clients,anonymous"] * count
    (fake / "components").write_text("\n".join(lines) + "\n")
    p = run_restrict(fake)
    assert p.returncode == 1
    assert f"found {count} anonymous Max Clients Limit components" in p.stderr
    assert "changed nothing" in p.stderr
    assert "ARGV update" not in log(fake)


def test_restrict_fails_when_sign_in_fails(fake: Path) -> None:
    (fake / "login-fails").touch()
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "cannot sign in to Keycloak's master realm as 'admin'" in p.stderr
    assert "ARGV get" not in log(fake)


def test_restrict_fails_without_credentials(fake: Path) -> None:
    p = run_restrict(fake, KC_BOOTSTRAP_ADMIN_PASSWORD="")
    assert p.returncode == 1
    assert "no admin credentials" in p.stderr


def test_restrict_fails_on_a_dev_imported_realm_after_turning_registration_off(
    fake: Path,
) -> None:
    write_clients(fake, realm_clients(smoke_enabled=True))
    for user in ("alice", "bob", "carol", "dave"):
        write_user(fake, user, f"{user}@example.com")
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "now off in realm 'opencg' (Max Clients Limit 200 -> 0)" in p.stdout
    assert "imported in dev or test" in p.stderr
    for item in (
        "client opencg-smoke (enabled)",
        "client opencg-smoke-reader (enabled)",
        "client opencg-smoke-legal (enabled)",
        "client opencg-smoke-prune (enabled)",
        "client opencg-smoke-acme (enabled)",
        "user alice",
        "user bob",
        "user carol",
        "user dave",
    ):
        assert item in p.stderr, item
    assert "recreate the keycloak database" in p.stderr
    assert (fake / "max-clients").read_text().strip() == "0"


@pytest.mark.parametrize(
    "smoke",
    [
        "opencg-smoke-reader",
        "opencg-smoke-legal",
        "opencg-smoke-prune",
        "opencg-smoke-acme",
    ],
)
def test_restrict_catches_a_dev_realm_with_opencg_smoke_disabled(fake: Path, smoke: str) -> None:
    objects = realm_clients()
    for obj in objects:
        obj["enabled"] = obj["clientId"] == smoke or not str(obj["clientId"]).startswith(
            "opencg-smoke"
        )
    write_clients(fake, objects)
    p = run_restrict(fake)
    assert p.returncode == 1
    assert f"client {smoke} (enabled)" in p.stderr
    assert "client opencg-smoke (enabled)" not in p.stderr


def test_restrict_catches_a_surviving_dev_user(fake: Path) -> None:
    write_user(fake, "bob", "bob@example.com")
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "user bob" in p.stderr
    assert "users -r opencg -q username=bob -q exact=true" in log(fake)


@pytest.mark.parametrize("email", ["alice@corp.example.org", None])
def test_restrict_catches_a_dev_user_whose_email_changed(fake: Path, email: str | None) -> None:
    write_user(fake, "alice", email)
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "user alice" in p.stderr
    assert "imported in dev or test" in p.stderr


def test_restrict_catches_a_dev_user_whose_username_changed(fake: Path) -> None:
    write_user(fake, "carol.renamed", "carol@example.com")
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "user with email carol@example.com" in p.stderr
    assert "users -r opencg -q email=carol@example.com -q exact=true" in log(fake)


def test_restrict_checks_every_seeded_dev_user() -> None:
    seeded = json.loads((REPO / "infra" / "keycloak" / "realm-opencg-dev-users.json").read_text())
    users = [(u["username"], u["email"]) for u in seeded["users"]]
    assert users == [(n, f"{n}@example.com") for n in ("alice", "bob", "carol", "dave")]
    assert "for user in alice bob carol dave; do" in RESTRICT.read_text()


def test_restrict_leaves_other_users_alone(fake: Path) -> None:
    write_user(fake, "erin", "alice@corp.example.org")
    p = run_restrict(fake)
    assert p.returncode == 0, p.stderr


def test_restrict_fails_when_the_limit_does_not_read_back_as_zero(fake: Path) -> None:
    (fake / "update-noop").touch()
    p = run_restrict(fake)
    assert p.returncode == 1
    assert "the Max Clients Limit did not change" in p.stderr
    assert "now off" not in p.stdout


def test_expected_clients_match_the_script_and_the_runbook() -> None:
    block = re.search(r"^expected='(.*?)'$", RESTRICT.read_text(), re.S | re.M)
    assert block is not None
    assert block.group(1).split("\n") == EXPECTED_CLIENTS
    runbook = OPERATIONS.read_text()
    for client in EXPECTED_CLIENTS:
        assert f"`{client}`" in runbook, client


# --- idp-prod-check.sh --------------------------------------------------------

DOCKER_STUB = r"""#!/bin/bash
# Logs every compose call with the OPENCG__/KC_/COMPOSE_ names it can see, keeps
# a copy of the env files `up` receives, and makes `up` fail so the run is short.
# STUB_UP_SLEEP / STUB_DOWN_SLEEP slow those calls down; DONE marks a finished one.
# STUB_LEFTOVER_VOLUME is a volume `down` left behind; STUB_NO_IMAGE means the
# Postgres image was never built.
version="${STUB_COMPOSE_VERSION:-2.30.0}"
[ "$*" = "compose version --short" ] && { echo "$version"; exit 0; }
leaked=$(compgen -e | grep -E '^(OPENCG__|KC_|COMPOSE_)' | tr '\n' ' ')
printf 'CALL %s\nLEAKED %s\nPWD %s\n' "$*" "$leaked" "$PWD" >>"$STUB_LOG"
case "$1 $2" in
  "volume ls") [ -z "${STUB_LEFTOVER_VOLUME:-}" ] || echo "$STUB_LEFTOVER_VOLUME"; exit 0 ;;
  "image inspect") [ -z "${STUB_NO_IMAGE:-}" ] || exit 1; exit 0 ;;
esac
case " $* " in
  *" up "*)
    n=0; prev=""
    for a in "$@"; do
      if [ "$prev" = -f ]; then
        f=$((${f:-0} + 1)); cp "$a" "$STUB_DIR/compose-file-$f"
      fi
      if [ "$prev" = --env-file ]; then
        n=$((n + 1)); cp "$a" "$STUB_DIR/env-$n"
        stat -f '%Lp' "$a" 2>/dev/null >"$STUB_DIR/mode-$n" || stat -c '%a' "$a" >"$STUB_DIR/mode-$n"
        echo "$a" >"$STUB_DIR/path-$n"
      fi
      prev="$a"
    done
    sleep "${STUB_UP_SLEEP:-0}"
    printf 'DONE up\n' >>"$STUB_LOG"
    exit 1 ;;
  *" down "*)
    sleep "${STUB_DOWN_SLEEP:-0}"
    printf 'DONE down\n' >>"$STUB_LOG"
    [ -z "${STUB_DOWN_FAIL:-}" ] || { echo "stub: down failed" >&2; exit 1; } ;;
esac
exit 0
"""


@pytest.fixture
def stub(tmp_path: Path) -> Path:
    executable(tmp_path / "docker", DOCKER_STUB)
    return tmp_path


def prod_check_env(stub: Path, **env: str) -> dict[str, str]:
    e = clean_env(
        IDP_PROD_CHECK_DOCKER=str(stub / "docker"),
        STUB_LOG=str(stub / "calls.log"),
        STUB_DIR=str(stub),
        # Caller settings that must never reach the throwaway projects.
        OPENCG__ENVIRONMENT="dev",
        OPENCG__KEYCLOAK__ADMIN_PASSWORD="dev-only-keycloak-admin",
        KC_BOOTSTRAP_ADMIN_PASSWORD="dev-only-keycloak-admin",
        COMPOSE_PROFILES="dev",
        COMPOSE_PROJECT_NAME="opencg",
    )
    e.update(env)
    return e


def run_prod_check(stub: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(PROD_CHECK)],
        env=prod_check_env(stub, **env),
        capture_output=True,
        text=True,
        check=False,
    )


def test_prod_check_refuses_old_compose(stub: Path) -> None:
    p = run_prod_check(stub, STUB_COMPOSE_VERSION="2.24.3")
    assert p.returncode == 1
    assert "docker compose 2.24.3 is too old" in p.stderr
    assert not (stub / "calls.log").exists()


def test_prod_check_refuses_an_unknown_environment(stub: Path) -> None:
    p = run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="dev")
    assert p.returncode == 1
    assert "IDP_PROD_CHECK_ENVIRONMENTS takes production, staging and unset" in p.stderr


def test_prod_check_isolates_each_run(stub: Path) -> None:
    p = run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="production")
    assert p.returncode == 1  # the stub's `up` fails
    assert "compose could not start postgres and keycloak" in p.stderr
    calls = (stub / "calls.log").read_text()
    assert set(re.findall(r"^LEAKED (.*)$", calls, re.M)) == {""}
    compose_calls = re.findall(r"^CALL (compose .*)$", calls, re.M)
    assert compose_calls
    for call in compose_calls:
        assert re.match(r"compose -p opencg-idp-prod-check-production-[0-9a-f]{8} ", call), call
        assert "--profile dev --profile idp" in call
        assert f"--env-file {REPO}/.env " not in call
    assert any(c.endswith(" up -d --build postgres keycloak") for c in compose_calls)
    assert compose_calls[-1].endswith(" down -v --remove-orphans")
    assert compose_calls[0].endswith(" up -d --build postgres keycloak")  # a fresh project

    env_file, keycloak_file = (stub / "env-1").read_text(), (stub / "env-2").read_text()
    assert "OPENCG__ENVIRONMENT=production\n" in env_file
    assert "OPENCG__KEYCLOAK__PUBLIC_URL=https://" in env_file
    assert re.search(r"^OPENCG__KEYCLOAK__ADMIN_PASSWORD=\S{20,}$", keycloak_file, re.M)
    assert "dev-only-" not in env_file + keycloak_file
    assert "OPENCG__KEYCLOAK__" not in env_file.replace("OPENCG__KEYCLOAK__HOST_PORT", "").replace(
        "OPENCG__KEYCLOAK__PUBLIC_URL", ""
    )
    assert (stub / "compose-file-1").read_text() == (
        REPO / "infra" / "compose" / "docker-compose.yml"
    ).read_text()
    override = (stub / "compose-file-2").read_text()
    (project,) = project_names(stub)
    run_id = project.rsplit("-", 1)[1]
    assert re.search(
        rf"^  postgres:\n    image: opencg/postgres-age:idp-prod-check-{run_id}$", override, re.M
    )
    for service in ("pipeline", "ingestion", "mcp-server", "admin-ui"):
        assert re.search(rf"^  {service}:\n    env_file: !override \[\]$", override, re.M), service
    assert not (stub / "compose-file-3").exists()
    assert (stub / "mode-1").read_text().strip() == "600"
    assert (stub / "mode-2").read_text().strip() == "600"
    work = Path((stub / "path-1").read_text().strip()).parents[1]
    assert not work.exists()


def test_prod_check_unset_run_has_no_environment_line(stub: Path) -> None:
    run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="unset")
    assert "OPENCG__ENVIRONMENT" not in (stub / "env-1").read_text()
    assert re.search(
        r"compose -p opencg-idp-prod-check-unset-[0-9a-f]{8} ", (stub / "calls.log").read_text()
    )


def test_prod_check_fails_without_a_temporary_directory(stub: Path) -> None:
    bindir = stub / "bin"
    bindir.mkdir()
    executable(bindir / "mktemp", "#!/bin/sh\nexit 1\n")
    p = run_prod_check(stub, PATH=f"{bindir}:{os.environ['PATH']}")
    assert p.returncode == 1
    assert "could not create a temporary directory" in p.stderr
    assert not (stub / "calls.log").exists()


def test_prod_check_tears_down_right_after_a_failed_up(stub: Path) -> None:
    run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="production unset")
    calls = re.findall(
        r"^CALL compose -p (\S+) .* (up|down) ", (stub / "calls.log").read_text(), re.M
    )
    for environment in ("production", "unset"):
        mine = [
            verb for name, verb in calls if name.startswith(f"opencg-idp-prod-check-{environment}-")
        ]
        assert mine == ["up", "down"], (environment, mine)


def project_names(stub: Path) -> set[str]:
    return set(re.findall(r"^CALL compose -p (\S+) ", (stub / "calls.log").read_text(), re.M))


def postgres_image(stub: Path) -> str:
    match = re.search(r"^    image: (\S+)$", (stub / "compose-file-2").read_text(), re.M)
    assert match is not None
    return match.group(1)


def test_prod_check_names_each_run_apart(tmp_path: Path) -> None:
    names, images = [], []
    for run in ("first", "second"):
        d = tmp_path / run
        d.mkdir()
        executable(d / "docker", DOCKER_STUB)
        run_prod_check(d, IDP_PROD_CHECK_ENVIRONMENTS="production")
        names.append(project_names(d))
        images.append(postgres_image(d))
    assert len(names[0]) == len(names[1]) == 1
    assert names[0] != names[1]
    assert images[0] != images[1]


def test_prod_check_checks_for_leftovers_after_each_teardown(stub: Path) -> None:
    run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="production")
    calls = re.findall(r"^CALL (.*)$", (stub / "calls.log").read_text(), re.M)
    (project,) = project_names(stub)
    label = f"--filter label=com.docker.compose.project={project}"
    down = next(i for i, c in enumerate(calls) if c.endswith(" down -v --remove-orphans"))
    after = calls[down + 1 :]
    assert f"ps -a {label} --format {{{{.Names}}}}" in after
    assert f"volume ls -q {label}" in after
    assert f"network ls -q {label}" in after


def test_prod_check_fails_when_teardown_leaves_a_volume(stub: Path) -> None:
    p = run_prod_check(
        stub, IDP_PROD_CHECK_ENVIRONMENTS="production", STUB_LEFTOVER_VOLUME="pgdata-left"
    )
    assert p.returncode == 1
    (project,) = project_names(stub)
    assert f"compose project {project} left behind: volume pgdata-left" in p.stderr
    assert "production: teardown failed" in p.stderr
    # cleanup retries a project something was left of
    assert (stub / "calls.log").read_text().count(" down -v --remove-orphans") == 2


def test_prod_check_removes_its_postgres_image_last(stub: Path) -> None:
    run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="production unset")
    calls = re.findall(r"^CALL (.*)$", (stub / "calls.log").read_text(), re.M)
    image = postgres_image(stub)
    assert calls[-1] == f"image rm {image}"
    assert calls.count(f"image rm {image}") == 1


def test_prod_check_skips_removing_an_image_it_never_built(stub: Path) -> None:
    p = run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="production", STUB_NO_IMAGE="1")
    assert "image rm" not in (stub / "calls.log").read_text()
    assert "could not remove image" not in p.stderr


def test_prod_check_fails_and_says_how_when_teardown_fails(stub: Path) -> None:
    p = run_prod_check(stub, IDP_PROD_CHECK_ENVIRONMENTS="production", STUB_DOWN_FAIL="1")
    assert p.returncode == 1
    (project,) = project_names(stub)
    assert "stub: down failed" in p.stderr
    assert (
        f"could not tear down compose project {project}; finish with: docker compose -p {project} down -v --remove-orphans"
        in p.stderr
    )
    assert "production: teardown failed" in p.stderr
    # cleanup retries a project whose teardown failed
    assert (stub / "calls.log").read_text().count(" down -v --remove-orphans") == 2


def test_prod_check_reports_a_failed_teardown_on_a_signal(stub: Path) -> None:
    proc = subprocess.Popen(
        ["bash", str(PROD_CHECK)],
        env=prod_check_env(
            stub, IDP_PROD_CHECK_ENVIRONMENTS="production", STUB_UP_SLEEP="1", STUB_DOWN_FAIL="1"
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        wait_for(stub / "calls.log", " up -d --build postgres keycloak")
        proc.send_signal(signal.SIGTERM)
        _, err = proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 143
    assert "could not tear down compose project opencg-idp-prod-check-production-" in err


def wait_for(path: Path, text: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and text in path.read_text():
            return
        time.sleep(0.05)
    raise AssertionError(f"{text!r} never appeared in {path}")


def test_prod_check_finishes_teardown_despite_a_second_signal(stub: Path) -> None:
    log = stub / "calls.log"
    proc = subprocess.Popen(
        ["bash", str(PROD_CHECK)],
        env=prod_check_env(
            stub, IDP_PROD_CHECK_ENVIRONMENTS="production", STUB_UP_SLEEP="1", STUB_DOWN_SLEEP="1"
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for(log, " up -d --build postgres keycloak")
        proc.send_signal(signal.SIGTERM)
        wait_for(log, "DONE up")
        deadline = time.monotonic() + 20
        while log.read_text().count(" down -v --remove-orphans") < 1:
            assert time.monotonic() < deadline, "cleanup never started its teardown"
            time.sleep(0.05)
        proc.send_signal(signal.SIGINT)  # during cleanup's `down -v`
        assert proc.wait(timeout=30) == 143
    finally:
        if proc.poll() is None:
            proc.kill()
    text = log.read_text()
    assert text.count(" down -v --remove-orphans") == text.count("DONE down") == 1
    assert not Path((stub / "path-1").read_text().strip()).parents[1].exists()


def test_prod_check_runs_a_docker_command_whose_path_has_a_space(tmp_path: Path) -> None:
    spaced = tmp_path / "docker dir"
    spaced.mkdir()
    executable(spaced / "docker", DOCKER_STUB)
    p = run_prod_check(
        tmp_path,
        IDP_PROD_CHECK_DOCKER=str(spaced / "docker"),
        IDP_PROD_CHECK_ENVIRONMENTS="production",
    )
    assert "compose could not start postgres and keycloak" in p.stderr  # the stub's `up` fails
    assert "compose -p opencg-idp-prod-check-production-" in (tmp_path / "calls.log").read_text()


# --- tests/smoke/lib.sh -------------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "ci", "verdict"),
    [
        ("on for local URIs, max 200 clients", "", "pass"),
        ("on for local URIs, max 200 clients", "true", "pass"),
        ("", "", "skip"),
        ("", "true", "fail"),
        ("off", "", "fail"),
        ("off", "true", "fail"),
    ],
)
def test_smoke_registration_verdict(tmp_path: Path, setting: str, ci: str, verdict: str) -> None:
    env = clean_env(OPENCG_ROOT=str(tmp_path))
    env.pop("CI", None)
    if ci:
        env["CI"] = ci
    p = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{REPO}/tests/smoke/lib.sh" && idp_registration_verdict "$1"',
            "_",
            setting,
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == verdict


CURL_STUB = r"""#!/bin/bash
# Logs each call with the bearer token from its -H @file header, answers 204.
header=""
prev=""
for a in "$@"; do
  [ "$prev" = -H ] && case "$a" in @*) header="${a#@}" ;; esac
  prev="$a"
done
token="$( [ -n "$header" ] && sed -n 's/^authorization: Bearer //p' "$header")"
printf 'CURL %s TOKEN %s\n' "${@: -1}" "$token" >>"$CURL_LOG"
printf '204'
"""


def run_lib(tmp_path: Path, script: str) -> subprocess.CompletedProcess[str]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    executable(bindir / "curl", CURL_STUB)
    env = clean_env(
        OPENCG_ROOT=str(tmp_path),
        KEYCLOAK_URL="http://keycloak.test:8380",
        PATH=f"{bindir}:{os.environ['PATH']}",
        CURL_LOG=str(tmp_path / "curl.log"),
    )
    return subprocess.run(
        [
            "bash",
            "-c",
            f'set -euo pipefail; source "{REPO}/tests/smoke/lib.sh"; auth_init; {script}',
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_smoke_dcr_cleanup_deletes_leftover_probe_clients_with_their_tokens(tmp_path: Path) -> None:
    p = run_lib(
        tmp_path,
        """
        printf '{"client_id":"cid-local","registration_access_token":"rat-local"}' >"$AUTH_HEADER_DIR/dcr-local.json"
        printf '{"client_id":"cid-remote","registration_access_token":"rat-remote"}' >"$AUTH_HEADER_DIR/dcr-remote.json"
        printf '{"error":"insufficient_scope"}' >"$AUTH_HEADER_DIR/dcr-refused.json"
        dcr_cleanup
        ls -A "$AUTH_HEADER_DIR"
        auth_cleanup
        """,
    )
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == ""  # every response and header file is gone
    calls = sorted((tmp_path / "curl.log").read_text().splitlines())
    issuer = "http://keycloak.test:8380/realms/opencg"
    assert calls == [
        f"CURL {issuer}/clients-registrations/openid-connect/cid-local TOKEN rat-local",
        f"CURL {issuer}/clients-registrations/openid-connect/cid-remote TOKEN rat-remote",
    ]


def test_smoke_dcr_delete_drops_the_response_so_cleanup_skips_it(tmp_path: Path) -> None:
    p = run_lib(
        tmp_path,
        """
        printf '{"client_id":"cid-local","registration_access_token":"rat-local"}' >"$AUTH_HEADER_DIR/dcr-local.json"
        echo "delete=$(dcr_delete local)"
        dcr_cleanup
        auth_cleanup
        """,
    )
    assert p.returncode == 0, p.stderr
    assert "delete=204" in p.stdout
    assert len((tmp_path / "curl.log").read_text().splitlines()) == 1


def test_smoke_exit_trap_cleans_probe_clients_before_removing_tokens() -> None:
    body = (REPO / "tests" / "smoke" / "run.sh").read_text()
    cleanup = body[body.index("cleanup() {") :]
    cleanup = cleanup[: cleanup.index("\n}\n")]
    assert "dcr_cleanup" in cleanup
    assert cleanup.index("dcr_cleanup") < cleanup.index("auth_cleanup")


@pytest.mark.parametrize("name", ["IDP_ADMIN_USER", "IDP_ADMIN_PASSWORD"])
def test_make_never_expands_idp_admin_credentials(tmp_path: Path, name: str) -> None:
    marker = tmp_path / "expanded"
    p = subprocess.run(
        ["make", "-n", "-C", str(REPO), "idp-restrict-registration"],
        env=clean_env(**{name: f"$(shell touch {marker})"}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stderr
    assert not marker.exists()
    assert "-e IDP_ADMIN_USER -e IDP_ADMIN_PASSWORD" in p.stdout
    assert str(marker) not in p.stdout


def test_workflow_runs_on_everything_the_check_builds_from() -> None:
    workflow = (REPO / ".github" / "workflows" / "idp-prod-check.yml").read_text()
    paths = re.findall(r"^      - (\S+)$", workflow, re.M)
    for path in (
        "infra/keycloak/**",
        "infra/compose/docker-compose.yml",
        "infra/postgres/**",
        "Makefile",
        "tests/smoke/idp-prod-check.sh",
        ".github/workflows/idp-prod-check.yml",
    ):
        assert path in paths, path
