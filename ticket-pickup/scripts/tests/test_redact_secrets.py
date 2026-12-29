import json
import pathlib
import subprocess
import sys

import pytest
from redact_secrets import redact

SCRIPT = pathlib.Path(__file__).parent.parent / "redact_secrets.py"


def test_redacts_aws_access_key_id() -> None:
    result = redact("key=AKIAABCDEFGHIJKLMNOP")
    assert "AKIAABCDEFGHIJKLMNOP" not in result
    assert "[REDACTED]" in result


def test_redacts_aws_sts_temporary_key() -> None:
    result = redact("key=ASIAABCDEFGHIJKLMNOPQRSTUV")
    assert "ASIAABCDEFGHIJKLMNOPQRSTUV" not in result


def test_redacts_github_classic_pat() -> None:
    token = "ghp_" + "a" * 36
    result = redact(f"token: {token}")
    assert token not in result


def test_redacts_github_fine_grained_pat() -> None:
    token = "github_pat_" + "a" * 20
    result = redact(f"token: {token}")
    assert token not in result


def test_redacts_pem_private_key_block() -> None:
    pem = "-----BEGIN RSA PRIVATE KEY-----\nabc123\n-----END RSA PRIVATE KEY-----"
    result = redact(f"here is a key:\n{pem}\nend")
    assert "abc123" not in result
    assert "[REDACTED]" in result


def test_redacts_pgp_private_key_block() -> None:
    pgp = (
        "-----BEGIN PGP PRIVATE KEY BLOCK-----\nabc123\n"
        "-----END PGP PRIVATE KEY BLOCK-----"
    )
    result = redact(pgp)
    assert "abc123" not in result


def test_redacts_slack_token() -> None:
    token = "xoxb-" + "1" * 12
    result = redact(f"slack token {token}")
    assert token not in result


def test_redacts_stripe_live_secret_key() -> None:
    token = "sk_live_" + "a" * 12
    result = redact(f"stripe key {token}")
    assert token not in result


def test_redacts_stripe_live_publishable_key() -> None:
    token = "pk_live_" + "a" * 12
    result = redact(f"stripe key {token}")
    assert token not in result


def test_redacts_npm_token() -> None:
    token = "npm_" + "a" * 30
    result = redact(f"npm token {token}")
    assert token not in result


def test_redacts_google_api_key() -> None:
    token = "AIza" + "a" * 35
    result = redact(f"google key {token}")
    assert token not in result


def test_redacts_bearer_token_with_digit() -> None:
    result = redact("Authorization: Bearer abc123XYZ.def456")
    assert "abc123XYZ.def456" not in result


def test_does_not_redact_bearer_slash_phrase_without_digit() -> None:
    result = redact("See the Bearer auth/authz docs for details")
    assert result == "See the Bearer auth/authz docs for details"


def test_redacts_labeled_token_value() -> None:
    result = redact("token: abc12345XYZ")
    assert "abc12345XYZ" not in result
    assert "token:" in result


def test_redacts_labeled_api_key_json_value() -> None:
    result = redact('{"api_key": "sk-abcdefgh12345678"}')
    assert "sk-abcdefgh12345678" not in result
    # the capture-group split exists so redaction leaves the file valid JSON
    # (the redacted temp files are fed straight back into jq)
    assert json.loads(result) == {"api_key": "[REDACTED]"}


def test_redacts_compound_label_aws_secret_access_key() -> None:
    result = redact("aws_secret_access_key=abcd12345678wxyz")
    assert "abcd12345678wxyz" not in result


def test_redacts_compound_label_uppercase_led_continuation() -> None:
    result = redact("SecretAccessKey: abcd12345678wxyz")
    assert "abcd12345678wxyz" not in result


def test_does_not_redact_secretary_word() -> None:
    result = redact("The secretary: sent the memo yesterday")
    assert result == "The secretary: sent the memo yesterday"


def test_labeled_pattern_stays_linear_on_long_uppercase_run(
    tmp_path: pathlib.Path,
) -> None:
    """LABEL_PATTERN's uppercase-led continuation must stay an atomic
    group. Dropping the `(?>...)` reintroduces catastrophic backtracking on a
    long uppercase run with no reachable `:`/`=` — a realistic shape for the
    untrusted PR text this script processes — which all the other tests still
    pass through happily. Run out-of-process so a regression fails on the
    timeout instead of hanging the suite forever."""
    f = tmp_path / "probe.json"
    f.write_text("SECRET" + "A" * 300)
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(f)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("redact() did not complete on a 300-char uppercase run (ReDoS)")
    # without this the test passes vacuously if the script dies instantly for
    # an unrelated reason (import error, the version guard tripping)
    assert result.returncode == 0, result.stderr


def test_cli_redacts_file_in_place(tmp_path: pathlib.Path) -> None:
    f = tmp_path / "data.json"
    f.write_text('{"token": "abc12345XYZ"}')
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(f)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "abc12345XYZ" not in f.read_text()


def test_cli_warns_on_nonexistent_path(tmp_path: pathlib.Path) -> None:
    missing = tmp_path / "missing.json"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(missing)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "missing.json" in result.stderr


def test_cli_still_redacts_remaining_paths_when_one_fails(
    tmp_path: pathlib.Path,
) -> None:
    """Both SKILL.md call sites pass two paths and tell the agent to skip
    only the sections for "the affected file(s)" — so a failure on one path
    must still leave the others fully redacted."""
    missing = tmp_path / "missing.json"
    good = tmp_path / "good.json"
    good.write_text('{"token": "abc12345XYZ"}')
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(missing), str(good)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "missing.json" in result.stderr
    assert "abc12345XYZ" not in good.read_text()


def test_cli_refuses_to_follow_symlink(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "real.json"
    target.write_text('{"token": "abc12345XYZ"}')
    link = tmp_path / "link.json"
    link.symlink_to(target)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(link)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "symlink" in result.stderr
    assert "abc12345XYZ" in target.read_text()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("TOKEN=abc", "TOKEN=[REDACTED]"),
        ("password: hunter2", "password: [REDACTED]"),
        ("secret=x", "secret=[REDACTED]"),
        ("password=nonesuch", "password=[REDACTED]"),
        ("password=null!x", "password=[REDACTED]"),
        ("password={Abc123", "password=[REDACTED]"),
        ("password=((((((((", "password=[REDACTED]"),
        ("token: \\abc", "token: [REDACTED]"),
        ("password: \\nimbus2000x", "password: [REDACTED]"),
    ],
)
def test_redacts_short_labeled_value(text: str, expected: str) -> None:
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "token: none.",
        "token=None",
        "def f(token: str) -> None",
        '{"token": null, "secret": false}',
        "def f(token=None):",
        "def f(token: str):",
        "`token: none`",
        '{"token": {"a": 1}}',
        '{"token": []}',
        "token == x",
    ],
)
def test_leaves_non_secret_literals(text: str) -> None:
    assert redact(text) == text


@pytest.mark.parametrize(
    "template",
    [
        "secret: token: {}",
        "secret:\n  token: {}",
        "Rotate the token:\nSecret: {}",
        "password: API_KEY = {}",
        'token: SECRET: "{}"',
        "secret: api_key: {}",
        "token: password: {}",
        "Rotate the token:\\nPassword: {}",
        "secret: {{token: {}}}",
        "password: <token: {}>",
    ],
)
@pytest.mark.parametrize("secret", ["abc", "Zq8vN3kLp0XwT7"])
def test_label_before_label_does_not_hide_secret(template: str, secret: str) -> None:
    assert secret not in redact(template.format(secret))


@pytest.mark.parametrize("value", ["MySecret=", "client_token:x"])
def test_long_value_containing_a_label_is_still_redacted(value: str) -> None:
    assert redact(f"password={value}") == "password=[REDACTED]"


@pytest.mark.parametrize(
    "probe",
    [
        "token=none" + ")" * 100_000,
        "token=none) " * 50_000,
        "token=" * 50_000,
        "token=" + ")" * 100_000 + "x",
        "token=" + "token" * 50_000,
        "token=token" + " " * 100_000,
    ],
    ids=lambda probe: f"{len(probe)}-chars",
)
def test_labeled_value_pattern_stays_linear(tmp_path: pathlib.Path, probe: str) -> None:
    f = tmp_path / "probe.txt"
    f.write_text(probe)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(f)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("curl https://user:pw@example.com/x", "curl https://[REDACTED]@example.com/x"),
        ("redis://:pw@host:6379", "redis://[REDACTED]@host:6379"),
        ("https://u:p@ss@host/x", "https://[REDACTED]@host/x"),
        ("smtp://user@example.com:pw@host", "smtp://[REDACTED]@host"),
    ],
)
def test_redacts_url_userinfo(text: str, expected: str) -> None:
    assert redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "ssh://git@github.com/org/repo.git",
        "http://localhost:8080/p@x",
        "https://example.com:8080?email=a@b.com",
        '["https://example.com:8080","a@b.com"]',
        r"http://localhost:8080\n@reviewer",
        "`http://localhost:8080`@reviewer",
        "<http://localhost:8080>@reviewer",
    ],
)
def test_leaves_url_without_password(text: str) -> None:
    assert redact(text) == text


@pytest.mark.parametrize(
    "probe",
    ["https://" + "a:" * 100_000, "://a:b" * 50_000, "://u:" + "@" * 100_000],
    ids=lambda probe: f"{len(probe)}-chars",
)
def test_url_userinfo_pattern_stays_linear(tmp_path: pathlib.Path, probe: str) -> None:
    f = tmp_path / "probe.txt"
    f.write_text(probe)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(f)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "body",
    [
        "set token:\n next",
        "the secret:\tx",
        "secret: token:\nsee docs",
        "token: \u2014 see docs",
        "password: \u00e9",
        "token:\x0c",
    ],
)
def test_json_escapes_after_a_label_stay_valid_json(body: str) -> None:
    json.loads(redact(json.dumps({"body": body})))


@pytest.mark.parametrize(
    "text",
    [
        "jdbc:sqlserver://db:1433;password=Zq8vN3k@Lp0XwT7",
        "redis://cache:6379,password=Zq8v@N3kLp0XwT7",
        "https://example.com:443,secret:x@N3kLp0XwT7",
    ],
)
def test_url_pattern_does_not_hide_a_label(text: str) -> None:
    assert "N3k" not in redact(text) and "Lp0XwT7" not in redact(text)


@pytest.mark.parametrize(
    "body", ['password:\n"hunter2"', "token:\t'hunter2'", 'secret:\r\n"hunter2"']
)
def test_redacts_quoted_value_after_a_json_escape(body: str) -> None:
    result = redact(json.dumps({"body": body}))
    assert "hunter2" not in result
    json.loads(result)
