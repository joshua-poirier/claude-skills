import pathlib
import subprocess
import sys

from redact_secrets import redact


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
    assert result.startswith('{"api_key"')


def test_redacts_compound_label_aws_secret_access_key() -> None:
    result = redact("aws_secret_access_key=abcd12345678wxyz")
    assert "abcd12345678wxyz" not in result


def test_redacts_compound_label_uppercase_led_continuation() -> None:
    result = redact("SecretAccessKey: abcd12345678wxyz")
    assert "abcd12345678wxyz" not in result


def test_does_not_redact_secretary_word() -> None:
    result = redact("The secretary: sent the memo yesterday")
    assert result == "The secretary: sent the memo yesterday"


def test_cli_redacts_file_in_place(tmp_path: pathlib.Path) -> None:
    f = tmp_path / "data.json"
    f.write_text('{"token": "abc12345XYZ"}')
    script = pathlib.Path(__file__).parent.parent / "redact_secrets.py"
    result = subprocess.run(
        [sys.executable, str(script), str(f)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "abc12345XYZ" not in f.read_text()


def test_cli_warns_on_nonexistent_path(tmp_path: pathlib.Path) -> None:
    missing = tmp_path / "missing.json"
    script = pathlib.Path(__file__).parent.parent / "redact_secrets.py"
    result = subprocess.run(
        [sys.executable, str(script), str(missing)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "missing.json" in result.stderr


def test_cli_refuses_to_follow_symlink(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "real.json"
    target.write_text('{"token": "abc12345XYZ"}')
    link = tmp_path / "link.json"
    link.symlink_to(target)
    script = pathlib.Path(__file__).parent.parent / "redact_secrets.py"
    result = subprocess.run(
        [sys.executable, str(script), str(link)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "symlink" in result.stderr
    assert "abc12345XYZ" in target.read_text()
