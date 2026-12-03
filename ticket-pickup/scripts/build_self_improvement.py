"""Deterministic builder for /ticket-pickup's .context/self-improvement.md:
PR and Copilot records fetched via gh, capped, and redacted. Replaces a
collation-only sub-agent prompt."""

import argparse
import json
import os
import subprocess  # nosec B404
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from redact_secrets import redact

_SHELL_TIMEOUT_SECONDS = 60
COUNT_CAP = 40
BYTE_CAP = 200_000
_TS_FIELDS = ("createdAt", "submittedAt", "created_at")


def _default_run_shell(cmd: list[str]) -> str:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            text=True,
            timeout=_SHELL_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command {cmd} timed out after {_SHELL_TIMEOUT_SECONDS}s"
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Command {cmd} could not be run: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def _sort_key(item: dict) -> Any:
    # jq's `//` skips only null/false, so "" is a valid value
    for field in _TS_FIELDS:
        value = item.get(field)
        if value is not None and value is not False:
            return value
    return ""


def cap(items: list[dict]) -> dict:
    ordered = sorted(items, key=_sort_key)[::-1]
    total = len(ordered)
    return {
        "kept": ordered[:COUNT_CAP],
        "total": total,
        "omitted": max(total - COUNT_CAP, 0),
    }


def render_json_section(name: str, payload: dict, note: str | None) -> str:
    body = json.dumps(payload, indent=2, ensure_ascii=False)
    size = len(body.encode("utf-8"))
    if size > BYTE_CAP:
        return (
            f"## {name}\n{name} omitted — content was {size} bytes, "
            "exceeding the ~200 KB cap.\n"
        )
    out = f"## {name}\n```json\n{body}\n```\n"
    return out + note + "\n" if note else out


def header_section(url: str, now: datetime) -> str:
    return (
        "# Self-Improvement Context\n"
        f"Generated: {now.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        f"PR: {url}\n"
    )


def _clause(capped: dict, label: str) -> str | None:
    if not capped["omitted"]:
        return None
    return (
        f"showing {COUNT_CAP} most-recent of {capped['total']} {label} "
        f"({capped['omitted']} omitted)"
    )


def _note(prefix: str, clauses: list[str | None]) -> str | None:
    parts = [c for c in clauses if c]
    return f"{prefix}: {'; '.join(parts)}." if parts else None


def pr_record_section(pr: dict) -> str:
    comments = cap(pr.get("comments") or [])
    reviews = cap(pr.get("reviews") or [])
    note = _note(
        "PR Record",
        [
            _clause(comments, "comments"),
            _clause(reviews, "reviews"),
        ],
    )
    payload = {"comments": comments["kept"], "reviews": reviews["kept"]}
    return render_json_section("PR Record", payload, note)


def _is_copilot(entry: dict, key: str) -> bool:
    login = (entry.get(key) or {}).get("login") or ""
    return "copilot" in login.lower()


def copilot_record_section(pr: dict, inline: list[dict]) -> str:
    pr_side = cap(
        [
            e
            for e in (pr.get("comments") or []) + (pr.get("reviews") or [])
            if _is_copilot(e, "author")
        ]
    )
    inline_side = cap([e for e in inline if _is_copilot(e, "user")])
    if pr_side["total"] == 0 and inline_side["total"] == 0:
        return "## Copilot Record\nCopilot: (none)\n"
    note = _note(
        "Copilot Record",
        [
            _clause(pr_side, "PR-side Copilot items"),
            _clause(inline_side, "inline-side Copilot items"),
        ],
    )
    payload = {"pr": pr_side["kept"], "inline": inline_side["kept"]}
    return render_json_section("Copilot Record", payload, note)


def _redact_strings(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redact_strings(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact_strings(v) for k, v in value.items()}
    return value


def _load_arrays(raw: str) -> list[dict]:
    decoder = json.JSONDecoder()
    items: list[dict] = []
    idx = 0
    while True:
        while idx < len(raw) and raw[idx].isspace():
            idx += 1
        if idx >= len(raw):
            return items
        arr, idx = decoder.raw_decode(raw, idx)
        if not isinstance(arr, list):
            raise ValueError(f"expected a JSON array, got {type(arr).__name__}")
        items += arr


def _result(status: str, out: str, redaction_failed: bool, reason: str | None) -> dict:
    return {
        "status": status,
        "path": out,
        "redaction_failed": redaction_failed,
        "reason": reason,
    }


def _write(out: str, text: str) -> None:
    # O_NOFOLLOW refuses a symlinked final component atomically (no check-then-use).
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o666)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def _safe_redact(text: str) -> str:
    try:
        return redact(text)
    except Exception:  # noqa: BLE001 — an unredactable error message is dropped, not leaked
        return "[error text withheld: redaction failed]"


def build(
    out: str,
    run_shell: Callable[[list[str]], str],
    now: datetime | None = None,
) -> dict:
    """Write the self-improvement context to `out`; never raises."""
    try:
        try:
            pr = json.loads(
                run_shell(["gh", "pr", "view", "--json", "number,url,comments,reviews"])
            )
        except Exception as exc:  # noqa: BLE001 — any fetch/parse failure becomes a marker
            if "no pull requests found" in str(exc).lower():
                marker = (
                    "Self-improvement context: no open PR found for this branch"
                    " — skipping collation."
                )
            else:
                detail = _safe_redact(" ".join(str(exc).split()))
                marker = (
                    f"Self-improvement context: PR fetch failed — {detail}"
                    " — skipping collation."
                )
            _write(out, marker + "\n")
            return _result("skipped", out, False, marker)

        number, url = pr["number"], pr["url"]
        try:
            inline_raw = run_shell(
                [
                    "gh",
                    "api",
                    "--paginate",
                    f"repos/{{owner}}/{{repo}}/pulls/{number}/comments",
                ]
            )
        except Exception:  # noqa: BLE001 — inline comments are best-effort
            inline_raw = "[]"
        try:
            inline = _load_arrays(inline_raw)
        except Exception:  # noqa: BLE001 — malformed inline output degrades to no comments
            inline = []

        redaction_failed = False
        try:
            pr_r, inline_r = _redact_strings(pr), _redact_strings(inline)
        except Exception:  # noqa: BLE001 — never render a partial redaction
            redaction_failed = True

        text = header_section(url, now or datetime.now(UTC))
        if not redaction_failed:
            text += (
                "\n"
                + pr_record_section(pr_r)
                + "\n"
                + copilot_record_section(pr_r, inline_r)
            )
        _write(out, text)
        return _result("written", out, redaction_failed, None)
    except Exception as exc:  # noqa: BLE001 — fail-soft contract, never raises
        return _result(
            "failed", out, False, _safe_redact(f"{type(exc).__name__}: {exc}")
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_self_improvement")
    parser.add_argument("--out", default=".context/self-improvement.md")
    parser.add_argument("--base", default=None)
    args = parser.parse_args(argv)
    result = build(args.out, _default_run_shell)
    print(json.dumps(result))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
