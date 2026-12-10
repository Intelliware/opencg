"""Regenerate compose-env-cases.json from the installed Docker Compose.

Each case is one or more env files (passed with --env-file, in order), the shell
variables Compose sees, and the variable to read. `expected` is the value
`docker compose config` resolves for it, or null when Compose rejects the files
or (with `"unset": true`) leaves the variable unset.
The shell parser (scripts/keycloak-env.sh) and the e2e copy
(services/admin-ui/e2e/dotenv.ts) are both tested against this file.

Run from the repository root (needs Docker; starts no container):

    uv run python scripts/tests/fixtures/generate_compose_env_cases.py
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

OUT = Path(__file__).with_name("compose-env-cases.json")

# (name, files, shell, variable). The variable is assigned in the last file and
# never set in the shell, so Compose's value is the file's.
CASES: list[tuple[str, list[str], dict[str, str], str]] = [
    ("plain", ["A=plain"], {}, "A"),
    ("export", ["export A=exported"], {}, "A"),
    ("leading-whitespace", ["   A=indented"], {}, "A"),
    ("spaces-around-equals", ["export  A = spaced eq"], {}, "A"),
    ("crlf", ["A=crlf\r"], {}, "A"),
    ("equals-in-value", ["A=a=b"], {}, "A"),
    ("last-wins", ["A=first\n# A=commented\nA=second"], {}, "A"),
    ("unquoted-comment", ["A=  v  # c"], {}, "A"),
    ("unquoted-hash-no-space", ["A=x#y"], {}, "A"),
    ("unquoted-backslash", [r"A=a\b"], {}, "A"),
    ("empty", ["A="], {}, "A"),
    ("colon", ["A: v1"], {}, "A"),
    ("export-colon", ["export A: v2"], {}, "A"),
    ("colon-no-space", ["A:v3"], {}, "A"),
    ("colon-single-quoted", ["A: 'sq # c'"], {}, "A"),
    ("dq", ['A="dq value"'], {}, "A"),
    ("dq-empty", ['A=""'], {}, "A"),
    ("dq-escaped-quote", [r'A="a\"b"'], {}, "A"),
    ("dq-escaped-backslash", [r'A="a\\b"'], {}, "A"),
    ("dq-backslash-before-end", [r'A="a\\"'], {}, "A"),
    ("dq-escapes", [r'A="n\nt\tr\rq\q"'], {}, "A"),
    ("dq-dollar-escape", [r'A="x\$y"'], {}, "A"),
    ("dq-then-text", ['A="v"tail'], {}, "A"),
    ("dq-then-comment", ['A="v" # c'], {}, "A"),
    ("dq-multiline", ['A="l1\nl2 \\" still"'], {}, "A"),
    ("sq", ["A='sq value'"], {}, "A"),
    ("sq-empty", ["A=''"], {}, "A"),
    ("sq-escaped-quote", [r"A='it\'s'"], {}, "A"),
    ("sq-backslash-n", [r"A='a\nb'"], {}, "A"),
    ("sq-double-backslash", [r"A='q\\'"], {}, "A"),
    ("sq-no-interpolation", ["A='x${NOPE:-d}$NOPE'"], {}, "A"),
    ("sq-multiline", ["A='l1\nl2'"], {}, "A"),
    ("sq-multiline-escaped-quote", ["A='it\\'s\nnext'"], {}, "A"),
    ("dollar-dollar", ["A=x$$y"], {}, "A"),
    ("dq-dollar-dollar", ['A="x$$y"'], {}, "A"),
    ("default-unset-empty", ["A=${NOPE:-}"], {}, "A"),
    ("default-unset", ["A=${NOPE:-d}"], {}, "A"),
    ("dq-default-unset-empty", ['A="${NOPE:-}"'], {}, "A"),
    ("dash-default", ["A=${NOPE-d}"], {}, "A"),
    ("set-but-empty", ["E=\nA=${E-d}|${E:-c}|${E+p}|${E:+q}"], {}, "A"),
    ("plus-set", ["S=x\nA=${S:+set}${S+also}"], {}, "A"),
    ("nested-default", ["A=${NOPE:-${ALSO:-deep}}"], {}, "A"),
    ("bare-reference", ["B=one\nA=$B-${B}"], {}, "A"),
    ("bare-unset", ["A=x$NOPE.y"], {}, "A"),
    ("lone-dollar", ["A=cost $ 5"], {}, "A"),
    ("shell-reference", ["A=${SHELLVAR:-no}"], {"SHELLVAR": "fromshell"}, "A"),
    ("shell-beats-earlier-line", ["SHELLVAR=file\nA=$SHELLVAR"], {"SHELLVAR": "fromshell"}, "A"),
    ("later-line-not-visible", ["A=${G:-fallback}\nG=real"], {}, "A"),
    ("second-file-sees-first", ["X=one", "A=${X:-fb}"], {}, "A"),
    ("first-file-not-visible-backwards", ["X=one\nA=$X", "X=two\nB=b"], {}, "X"),
    ("unterminated-dq", ['A="dummy-secret'], {}, "A"),
    ("unterminated-sq", ["A='dummy-secret"], {}, "A"),
    ("unterminated-dq-escaped-end", ['A="dummy \\" secret'], {}, "A"),
    ("unterminated-template", ["A=${dummy-secret"], {}, "A"),
    ("required-missing", ["A=${NOPE:?dummy-secret}"], {}, "A"),
    ("key-with-space", ["foo dummy-secret=x\nA=ok"], {}, "A"),
    ("bom", ["\ufeffA=bom"], {}, "A"),
    ("bom-before-comment", ["\ufeff# c\nA=after"], {}, "A"),
    ("unquoted-tab-hash", ["A=v\t# c"], {}, "A"),
    ("unquoted-space-tab-hash", ["A=v \t# c"], {}, "A"),
    ("unquoted-trailing-vertical-tab", ["A=v\x0b"], {}, "A"),
    ("dq-go-escapes", [r'A="a\ab\bf\fv\v"'], {}, "A"),
    ("dq-octal", [r'A="\0101"'], {}, "A"),
    ("dq-octal-not-three-digits", [r'A="x\01y\0z\08"'], {}, "A"),
    ("dq-octal-too-big", [r'A="x\0777y"'], {}, "A"),
    ("dq-octal-without-zero", [r'A="\101"'], {}, "A"),
    ("dq-octal-then-digit", [r'A="x\01011y"'], {}, "A"),
    ("sq-octal", [r"A='\0101'"], {}, "A"),
    ("bare-name-from-shell", ["A"], {"A": "fromshell"}, "A"),
    ("bare-name-unset", ["A"], {}, "A"),
    ("bare-name-shell-empty", ["A"], {"A": ""}, "A"),
    ("bare-name-export", ["  export A  "], {"A": "fromshell"}, "A"),
    ("bare-name-earlier-file", ["A=one", "A"], {}, "A"),
    ("bare-name-with-space", ["foo dummy-secret\nA=ok"], {}, "A"),
    ("name-punctuation", ["dummy/secret=x\nA=ok"], {}, "A"),
    ("name-brackets", ["B[0]=x\nA=ok"], {}, "A"),
    ("prototype-names", ["A=${constructor:-fallback}${toString-}${__proto__:+set}"], {}, "A"),
    ("second-file-empty-default", ["DB_BASE=base", "A=${DB_BASE:-}-kc"], {}, "A"),
]

UNSET = "__UNSET__"
COMPOSE = "services:\n  x:\n    image: alpine\n    environment:\n      V: ${%s-" + UNSET + "}\n"


def resolve(files: list[str], shell: dict[str, str], name: str) -> str | None:
    with tempfile.TemporaryDirectory() as d:
        args: list[str] = []
        for i, body in enumerate(files):
            path = Path(d) / f"f{i}.env"
            path.write_bytes((body + "\n").encode())
            args += ["--env-file", str(path)]
        (Path(d) / "c.yml").write_text(COMPOSE % name)
        env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), **shell}
        if "DOCKER_HOST" in os.environ:
            env["DOCKER_HOST"] = os.environ["DOCKER_HOST"]
        p = subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                "envcases",
                "-f",
                str(Path(d) / "c.yml"),
                *args,
                "config",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        if p.returncode:
            return None
        value = json.loads(p.stdout)["services"]["x"]["environment"]["V"]
        return value.replace("$$", "$")  # `config` escapes every `$` in its output


def main() -> None:
    version = subprocess.run(
        ["docker", "compose", "version", "--short"], capture_output=True, text=True, check=True
    ).stdout.strip()
    cases = []
    for n, f, s, v in CASES:
        value = resolve(f, s, v)
        case = {"name": n, "files": f, "shell": s, "variable": v}
        if value == UNSET:
            case.update(expected=None, unset=True)
        else:
            case["expected"] = value
        cases.append(case)
    OUT.write_text(json.dumps({"compose": version, "cases": cases}, indent=2) + "\n")
    print(f"wrote {len(cases)} cases from Docker Compose {version} to {OUT}")


if __name__ == "__main__":
    main()
