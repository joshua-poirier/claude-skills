"""Acceptance tests for ticket #766."""

from redact_secrets import redact


def test_url_userinfo_password_is_redacted() -> None:
    """`redact("curl https://user:pw@example.com/x")` does not contain `pw`."""
    assert "pw" not in redact("curl https://user:pw@example.com/x")


def test_short_labeled_value_is_redacted() -> None:
    """`redact("TOKEN=abc")` does not contain `abc`."""
    assert "abc" not in redact("TOKEN=abc")
