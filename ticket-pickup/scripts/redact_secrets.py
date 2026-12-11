"""Secret redaction for untrusted, externally-authored text.

Used by /ticket-pickup's Phase 6 self-improvement collation to scrub PR
comments and reviews (untrusted, externally-authored) before they are
transcribed into .context/self-improvement.md. Redacts well-known
self-identifying credential formats (AWS keys, GitHub PATs, PEM/PGP key
blocks, Slack/Stripe/npm/Google tokens, Bearer headers), labeled
key/value secrets (e.g. `token: abc123`, `"api_key": "sk-..."`), and URL
`user:password` userinfo (e.g. `https://user:pw@host`)."""

import argparse
import pathlib
import re
import sys

# The project's own interpreter is pinned to >=3.12 (see pyproject.toml),
# but this script is invoked by an LLM sub-agent as a bare `python3` — that
# may not resolve to the project-managed interpreter, so this runtime guard
# stays as defense-in-depth even though ruff considers it unreachable.
if sys.version_info < (3, 11):  # noqa: UP036 — defense-in-depth, see above
    print(
        "redact_secrets: requires Python 3.11+ (atomic-group regex support)",
        file=sys.stderr,
    )
    sys.exit(1)

# Bare, self-identifying tokens: safe to replace the whole match, no
# surrounding quotes involved. Each covers one well-known credential format.
WHOLE_MATCH_PATTERNS = [
    # AWS access key IDs: AKIA (long-term) and ASIA (STS temporary);
    # open-ended so an abutted/longer run is fully consumed
    r"A(?:KIA|SIA)[0-9A-Z]{16,}",
    # classic GitHub PATs: ghp_/gho_/ghu_/ghs_/ghr_
    r"gh[pousr]_[A-Za-z0-9]{36,}",
    r"github_pat_[A-Za-z0-9_]{20,}",  # GitHub fine-grained PATs
    # RSA/OpenSSH/generic PEM keys
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    # PGP key blocks (header ends in "BLOCK", not "KEY-----")
    r"-----BEGIN PGP PRIVATE KEY BLOCK-----[\s\S]*?-----END PGP PRIVATE KEY BLOCK-----",
    r"xox[baprs]-[A-Za-z0-9-]{10,}",  # Slack tokens
    r"[sp]k_live_[A-Za-z0-9]{10,}",  # Stripe live secret/publishable keys
    r"npm_[A-Za-z0-9]{30,}",  # npm access tokens
    r"AIza[0-9A-Za-z_-]{35,}",  # Google API keys
    # `Authorization: Bearer <token>` headers (space-separated, not
    # colon/equals — handled here rather than by LABEL_PATTERN
    # below); includes `+`/`/` for the standard base64 alphabet, not just
    # URL-safe base64; the digit lookahead requires the run to actually
    # look like a token (real tokens/JWTs always contain digits) so plain
    # slash-joined English phrases like "Bearer auth/authz" or "Bearer
    # scheme/handshake" are not over-redacted
    r"(?i)\bBearer\s+(?=[A-Za-z0-9+/\-_.=]*\d)[A-Za-z0-9+/\-_.=]{8,}",
]

# URL userinfo `user:password@`; both classes admit `@` so an email-address
# username matches up to the last `@` of the authority.
URL_USERINFO_PATTERN = re.compile(r'(?<=://)[^/\s:?#"`\\<>]*:[^/\s?#"`\\<>]+(?=@)')

# Labeled key/value secrets (e.g. `token: abc123`, `api_key="sk-..."` inside
# free-form comment prose, or a JSON key/value pair like `"token": "..."`
# where the key's own closing quote sits directly before the `:`/`=`).
# The label group also tolerates a compound key where the keyword is a
# PREFIX rather than the whole label -- e.g. `aws_secret_access_key`,
# `SecretAccessKey`, `SECRET_KEY` -- via an underscore/hyphen-joined
# continuation (`[_-][A-Za-z]+`) or an uppercase-led continuation
# (`(?=[A-Z])(?>[A-Za-z]+)`, case-sensitive even though the rest of the
# pattern is case-insensitive). Deliberately narrower than "any letters": a
# bare lowercase continuation with no separator is NOT allowed, so ordinary
# words that merely start with a keyword -- "secretary:", "tokenizer:",
# "passwordless:" -- do NOT match and are left untouched; only an explicit
# `_`/`-` separator or a capitalized continuation counts as "still part of
# the label". The uppercase-led continuation uses an ATOMIC group
# (`(?>...)`, requires Python 3.11+) rather than a plain `[A-Za-z]+`: a
# plain (non-atomic) `[A-Za-z]+` here is vulnerable to catastrophic
# backtracking (ReDoS) on a run of consecutive uppercase letters with no
# reachable `:`/`=` after it, because the engine would otherwise try
# exponentially many ways to re-partition the same run across repeated
# iterations of the surrounding `*`. The atomic group commits to the
# longest run in one shot with no backtracking, which also collapses the
# outer repetition to effectively one iteration for this branch, closing
# off the exponential blowup entirely (verified: linear time up to input
# length 500+, versus multi-second hangs at length ~25 without it) -- this
# matters because this script processes untrusted, externally-authored PR
# comment/review text (and plan excerpts), so an adversarial or accidental
# long uppercase run is a realistic input shape. Matches only up to the value,
# so a value that is itself a label (`secret: api_key: x`) is still matched as
# one and cannot hide `x`. Only the value is replaced, which keeps quoted
# values valid JSON; unquoted ones are not.
LABEL_PATTERN = re.compile(
    r"(?i)(?:api[_-]?key|token|secret|password)"
    r"(?:[_-][A-Za-z]+|(?=(?-i:[A-Z]))(?>[A-Za-z]+))*"
    # A JSON-escaped newline or tab is separator only if no value starts at its letter.
    r'\\?[\'"]?\s*[:=](?:\s|\\[nrt](?=[\s\\\'"]))*\\?[\'"]?'
)
VALUE_PATTERN = re.compile(r'[^\'",\s\\]+')
# Bare literals and punctuation (`token: none.`, `def f(token=None):`) are code.
CODE_LITERAL_PATTERN = re.compile(r"(?i)(?:none|null|true|false|str)?[{}\[\]()=.;:`]*")


def _labeled_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    done = 0
    for label in LABEL_PATTERN.finditer(text):
        # A value starting inside the last redacted run ends where that run did.
        if label.end() < done:
            continue
        value = VALUE_PATTERN.match(text, label.end())
        # 8+ characters are redacted even if they look like code.
        if not value or (
            len(value[0]) < 8 and CODE_LITERAL_PATTERN.fullmatch(value[0])
        ):
            continue
        start, done = value.span()
        # Take a lone backslash too, or `\u00e9` would leave an invalid JSON escape.
        spans.append((start - (text[start - 1] == "\\"), done))
    return spans


def redact(text: str) -> str:
    for pattern in WHOLE_MATCH_PATTERNS:
        text = re.sub(pattern, "[REDACTED]", text)
    # Both are found before either is replaced: replacing userinfo first would
    # eat the label in `://db:1433;password=p@ss` and leave `ss` behind.
    url_spans = [m.span() for m in URL_USERINFO_PATTERN.finditer(text)]
    parts: list[str] = []
    done = 0
    for start, end in sorted(url_spans + _labeled_spans(text)):
        if start >= done:
            parts += [text[done:start], "[REDACTED]"]
        done = max(done, end)
    return "".join(parts) + text[done:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="redact_secrets")
    parser.add_argument("paths", nargs="*", help="File paths to redact in place")
    args = parser.parse_args(argv)

    failed = False
    for path in args.paths:
        p = pathlib.Path(path)
        if p.is_symlink():
            print(
                f"redact_secrets: skipping {path}: refusing to follow symlink",
                file=sys.stderr,
            )
            failed = True
            continue
        try:
            # explicit utf-8, not the locale default: a LANG=C host (common
            # in containers/CI) would otherwise fail on any emoji, smart
            # quote, or non-English name in the PR JSON
            p.write_text(redact(p.read_text(encoding="utf-8")), encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"redact_secrets: skipping {path}: {exc}", file=sys.stderr)
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
