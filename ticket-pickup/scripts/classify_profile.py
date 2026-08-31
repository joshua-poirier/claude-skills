"""Risk-adaptive plan-review profile classifier for /ticket-pickup Phase 2.

Picks which adversarial-plan-review reviewers to run based on keyword
signals in the ticket text, so a routine ticket skips the full
five-reviewer fan-out for a small, cheaper subset. Reuses
adversarial-plan-review's own reviewer vocabulary (completeness,
feasibility, alternatives, scope, risk) — see
adversarial-plan-review/references/reviewer-domains.md."""

import json
import pathlib
import re
from typing import Any

PROFILES: dict[str, list[str]] = {
    "standard": ["completeness", "risk"],
    "data-security": ["completeness", "risk", "feasibility"],
    "cross-service": ["completeness", "risk", "alternatives", "feasibility"],
    "architecture": ["completeness", "feasibility", "alternatives", "scope", "risk"],
}

# Checked in this order — the first category with a keyword hit wins, so a
# ticket touching e.g. both architecture and data-security terms lands on
# the higher-coverage profile rather than the narrower one.
_PRIORITY = ("architecture", "cross-service", "data-security")

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "architecture": (
        "architecture",
        "architectural",
        "re-architect",
        "rearchitect",
        "major refactor",
        "major refactoring",
        "system design",
        "breaking change",
        "breaking changes",
    ),
    "cross-service": (
        "microservice",
        "microservices",
        "cross-service",
        "multiple services",
        "service boundary",
        "service boundaries",
        "distributed system",
        "distributed systems",
        "api contract",
        "api contracts",
        "downstream service",
        "downstream services",
        "upstream service",
        "upstream services",
        "inter-service",
    ),
    "data-security": (
        # Bare "auth" only matches whole-word uses (e.g. "the auth flow");
        # the derived forms below (authentication, authorization, oauth,
        # ...) are listed explicitly rather than via a wildcard suffix on
        # "auth" itself, since "author" also starts with "auth" and a
        # suffix wildcard would resurrect that false positive.
        "auth",
        "authentication",
        "authorization",
        "authorize",
        "authorized",
        "unauthorized",
        "oauth",
        "password",
        "credential",
        "credentials",
        "secret",
        "secrets",
        "token",
        "tokens",
        "encrypt",
        "encrypted",
        "encryption",
        "pii",
        "personal data",
        "security",
        "permission",
        "permissions",
        "access control",
        "access controls",
        "compliance",
        "compliant",
        "vulnerability",
        "vulnerabilities",
        "billing records",
        "payment data",
        "financial records",
        "drop table",
        "truncate table",
    ),
}


def classify(ticket_text: str, full_review: bool = False) -> dict[str, Any]:
    """Return {"profile", "reviewers", "rationale"} for the given ticket text.

    full_review forces the architecture profile unconditionally — the
    user-facing override for today's all-five behavior. Otherwise, empty or
    whitespace-only ticket text is treated as uncertain classification and
    fails safe to the architecture (full) profile. Keyword hits are then
    checked in priority order (architecture > cross-service >
    data-security); the first category with a hit wins. No hits in any
    category falls through to standard — the common case."""
    if full_review:
        return {
            "profile": "architecture",
            "reviewers": PROFILES["architecture"],
            "rationale": "forced by --full-review flag",
        }

    if not ticket_text.strip():
        return {
            "profile": "architecture",
            "reviewers": PROFILES["architecture"],
            "rationale": (
                "uncertain classification (empty or unreadable ticket text)"
                " — failing safe to full review"
            ),
        }

    text = ticket_text.lower()
    for profile in _PRIORITY:
        hits = [
            kw for kw in _KEYWORDS[profile] if re.search(rf"\b{re.escape(kw)}\b", text)
        ]
        if hits:
            return {
                "profile": profile,
                "reviewers": PROFILES[profile],
                "rationale": f"matched keyword(s): {', '.join(hits)}",
            }

    return {
        "profile": "standard",
        "reviewers": PROFILES["standard"],
        "rationale": "no elevated-risk signal in ticket text — using default profile",
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="classify_profile")
    parser.add_argument("--ticket-file", required=True)
    parser.add_argument("--full-review", action="store_true")
    args = parser.parse_args(argv)

    try:
        ticket_text = pathlib.Path(args.ticket_file).read_text()
    except (OSError, UnicodeDecodeError):
        ticket_text = ""

    result = classify(ticket_text, full_review=args.full_review)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
