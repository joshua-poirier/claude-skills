import json
import pathlib
import subprocess
import sys

from classify_profile import PROFILES, classify


def test_classify_standard_when_no_keywords_match() -> None:
    result = classify("Add a button to the settings page that toggles dark mode.")
    assert result == {
        "profile": "standard",
        "reviewers": PROFILES["standard"],
        "rationale": "no elevated-risk signal in ticket text — using default profile",
    }


def test_classify_data_security_on_credential_keyword() -> None:
    result = classify("Rotate the OAuth credential used by the billing service.")
    assert result["profile"] == "data-security"
    assert result["reviewers"] == PROFILES["data-security"]
    assert "credential" in result["rationale"]


def test_classify_data_security_on_destructive_billing_keyword() -> None:
    result = classify(
        "Delete duplicate customer billing records from the production database."
    )
    assert result["profile"] == "data-security"


def test_classify_cross_service_on_microservice_keyword() -> None:
    result = classify(
        "Add a new field to the API contract shared across microservices."
    )
    assert result["profile"] == "cross-service"
    assert result["reviewers"] == PROFILES["cross-service"]


def test_classify_architecture_on_rearchitect_keyword() -> None:
    result = classify("Rearchitect the ingestion pipeline to use event sourcing.")
    assert result["profile"] == "architecture"
    assert result["reviewers"] == PROFILES["architecture"]


def test_classify_priority_architecture_wins_over_data_security() -> None:
    """A ticket touching both an architecture-level rewrite and an auth
    concern lands on the higher-coverage architecture profile, not the
    narrower data-security one."""
    result = classify("Rearchitect the auth token refresh flow.")
    assert result["profile"] == "architecture"


def test_classify_standard_ignores_auth_substring_in_author() -> None:
    """ "auth" must not match inside "author" — plain substring containment
    would misclassify this as data-security."""
    result = classify("Add an author bio field to blog posts.")
    assert result["profile"] == "standard"


def test_classify_data_security_on_authentication_derived_form() -> None:
    result = classify("Add authentication to the login flow.")
    assert result["profile"] == "data-security"


def test_classify_data_security_on_unauthorized_derived_form() -> None:
    result = classify("Block unauthorized requests to the admin API.")
    assert result["profile"] == "data-security"


def test_classify_data_security_on_plural_credentials() -> None:
    result = classify("Store AWS credentials securely in the vault.")
    assert result["profile"] == "data-security"


def test_classify_data_security_on_plural_permissions() -> None:
    result = classify("Update permissions for the admin role.")
    assert result["profile"] == "data-security"


def test_classify_data_security_on_encrypted_derived_form() -> None:
    result = classify("Ensure data is encrypted at rest.")
    assert result["profile"] == "data-security"


def test_classify_cross_service_on_plural_microservices() -> None:
    result = classify("Notify all microservices about the new event.")
    assert result["profile"] == "cross-service"


def test_classify_cross_service_on_plural_downstream_services() -> None:
    result = classify("This change affects multiple downstream services.")
    assert result["profile"] == "cross-service"


def test_classify_architecture_on_major_refactoring_gerund_form() -> None:
    result = classify("Major refactoring of the ingestion layer is required.")
    assert result["profile"] == "architecture"


def test_classify_empty_text_fails_safe_to_architecture() -> None:
    result = classify("")
    assert result["profile"] == "architecture"
    assert "uncertain" in result["rationale"]


def test_classify_whitespace_only_text_fails_safe_to_architecture() -> None:
    result = classify("   \n\t  ")
    assert result["profile"] == "architecture"


def test_classify_full_review_overrides_standard_signal() -> None:
    result = classify(
        "Add a button to the settings page that toggles dark mode.",
        full_review=True,
    )
    assert result == {
        "profile": "architecture",
        "reviewers": PROFILES["architecture"],
        "rationale": "forced by --full-review flag",
    }


def test_classify_full_review_overrides_data_security_signal() -> None:
    result = classify("Rotate the OAuth credential.", full_review=True)
    assert result["profile"] == "architecture"


def test_profiles_reuse_adversarial_plan_review_reviewer_vocabulary() -> None:
    """Every reviewer name used across all profiles must be one of
    adversarial-plan-review's five valid --reviewers values."""
    valid = {"completeness", "feasibility", "alternatives", "scope", "risk"}
    for reviewers in PROFILES.values():
        assert set(reviewers) <= valid


def _run_cli(
    tmp_path: pathlib.Path, args: list[str]
) -> subprocess.CompletedProcess[str]:
    script = pathlib.Path(__file__).parent.parent / "classify_profile.py"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def test_cli_classifies_ticket_file(tmp_path: pathlib.Path) -> None:
    ticket_file = tmp_path / "ticket.md"
    ticket_file.write_text("Add a button to the settings page.")
    result = _run_cli(tmp_path, ["--ticket-file", str(ticket_file)])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["profile"] == "standard"


def test_cli_full_review_flag(tmp_path: pathlib.Path) -> None:
    ticket_file = tmp_path / "ticket.md"
    ticket_file.write_text("Add a button to the settings page.")
    result = _run_cli(tmp_path, ["--ticket-file", str(ticket_file), "--full-review"])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["profile"] == "architecture"
    assert "full-review" in output["rationale"]


def test_cli_missing_ticket_file_fails_safe_to_architecture(
    tmp_path: pathlib.Path,
) -> None:
    result = _run_cli(tmp_path, ["--ticket-file", str(tmp_path / "missing.md")])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["profile"] == "architecture"


def test_cli_invalid_utf8_fails_safe_to_architecture(
    tmp_path: pathlib.Path,
) -> None:
    ticket_file = tmp_path / "ticket.md"
    ticket_file.write_bytes(b"\xff\xfe not valid utf-8")
    result = _run_cli(tmp_path, ["--ticket-file", str(ticket_file)])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["profile"] == "architecture"
