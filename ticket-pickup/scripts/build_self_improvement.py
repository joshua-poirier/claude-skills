"""Deterministic builder for /ticket-pickup's .context/self-improvement.md:
PR, Copilot, plan-review, and implementation records, capped and redacted.
Replaces a collation-only sub-agent prompt."""

import argparse
import json
import os
import re
import subprocess  # nosec B404
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from redact_secrets import redact

_SHELL_TIMEOUT_SECONDS = 60
COUNT_CAP = 40
BYTE_CAP = 200_000
_TS_FIELDS = ("createdAt", "submittedAt", "created_at")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")
_RUN_JSON = ".adversarial-plan-review/run.json"
_LEDGER = ".adversarial-plan-review/ledger.json"
_VERDICTS = ".adversarial-plan-review/verdicts-round-1.json"
_LOG_DIR = "adversarial-plan-review-log"
_PLAN = ".context/implementation-plan.md"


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


def _json_block(prefix: str, name: str, body: str) -> str:
    size = len(body.encode("utf-8"))
    if size > BYTE_CAP:
        return (
            f"{prefix} {name}\n{name} omitted — content was {size} bytes, "
            "exceeding the ~200 KB cap.\n"
        )
    return f"{prefix} {name}\n```json\n{body}\n```\n"


def render_json_section(name: str, payload: dict, note: str | None) -> str:
    out = _json_block("##", name, json.dumps(payload, indent=2, ensure_ascii=False))
    return out + note + "\n" if note and out.endswith("```\n") else out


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


def plan_review_section() -> str:
    head = "## Plan-Review Record\n"
    stale = head + "Plan-review record: stale/missing — "
    try:
        with open(_RUN_JSON, encoding="utf-8") as f:
            run = json.load(f)
    except (OSError, ValueError):
        run = None
    if not isinstance(run, dict):
        return stale + f"{_RUN_JSON} is missing or unreadable\n"
    plan_path = run.get("plan_path")
    if not isinstance(plan_path, str) or not os.path.isabs(plan_path):
        return stale + "its plan_path field is absent, or is not an absolute path\n"
    if not os.path.exists(plan_path):
        return stale + "the plan_path file no longer exists on disk\n"
    if os.path.realpath(plan_path) != os.path.realpath(_PLAN):
        return stale + "plan_path does not resolve to this run's plan\n"

    run_id = run.get("run_id")
    if (
        isinstance(run_id, str)
        and run_id not in ("", "..")
        and not {"/", "\\"} & set(run_id)
    ):
        try:
            with open(os.path.join(_LOG_DIR, f"{run_id}.json"), encoding="utf-8") as f:
                log = json.load(f)
            if isinstance(log, dict) and log.get("outcome") == "skipped-small":
                return (
                    head + "Plan-review record: skipped-small — no ledger/verdicts"
                    " (plan review skipped)\n"
                )
        except Exception:  # noqa: BLE001 — any log read failure falls through, as jq would  # nosec B110
            pass

    path = _RUN_JSON
    try:
        fields = {k: run.get(k) for k in ("run_id", "plan_path", "mode", "reviewers")}
        summary = redact(json.dumps(fields, indent=2))
        texts = {}
        for path in (_LEDGER, _VERDICTS):
            if path == _LEDGER or os.path.lexists(path):
                # O_NOFOLLOW: a planted symlink must not pull in another file.
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, encoding="utf-8") as f:
                    texts[path] = redact(f.read()).rstrip()
    except Exception as exc:  # noqa: BLE001 — never render a partial redaction
        detail = _safe_redact(" ".join(f"{path}: {exc}".split()))
        return stale + f"redaction failed: {detail}\n"

    out = head + _json_block("###", "run.json summary", summary)
    out += _json_block("###", "ledger.json", texts[_LEDGER])
    if _VERDICTS in texts:
        return out + _json_block("###", "verdicts-round-1.json", texts[_VERDICTS])
    return (
        out + "### verdicts-round-1.json\n"
        "verdicts-round-1.json not present — no findings were curated this run.\n"
    )


def implementation_section(base: str, run_shell: Callable[[list[str]], str]) -> str:
    head = f"## Implementation Record\nBase branch: {base}\n"
    try:
        if base.startswith("origin/"):
            run_shell(["git", "fetch", "origin", "--", base.removeprefix("origin/")])
        stat = run_shell(["git", "diff", f"{base}...HEAD", "--stat"])
    except Exception as exc:  # noqa: BLE001 — any git failure becomes a marker
        detail = _safe_redact(" ".join(str(exc).split()))
        return head + f"Implementation record: git diff failed — {detail}\n"
    raw = _safe_redact(stat).encode("utf-8")
    kept = raw[:BYTE_CAP].decode("utf-8", errors="ignore")
    if len(raw) > BYTE_CAP and "\n" in kept:
        kept = kept[: kept.rindex("\n") + 1]
    out = head + "```text\n" + kept.removesuffix("\n") + "\n```\n"
    omitted = len(raw) - len(kept.encode("utf-8"))
    if omitted:
        out += f"Implementation record: truncated — {omitted} bytes omitted.\n"
    return out


def build(
    out: str,
    run_shell: Callable[[list[str]], str],
    now: datetime | None = None,
    base: str = "origin/main",
) -> dict:
    """Write the self-improvement context to `out`; never raises."""
    try:
        branch = base.removeprefix("origin/")
        if not _BRANCH_RE.fullmatch(branch):
            return _result(
                "failed",
                out,
                False,
                f"invalid base branch {branch!r}: does not match allowlist",
            )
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
        text += (
            "\n"
            + plan_review_section()
            + "\n"
            + implementation_section(base, run_shell)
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
    parser.add_argument("--base", default="origin/main")
    args = parser.parse_args(argv)
    result = build(args.out, _default_run_shell, base=args.base)
    print(json.dumps(result))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
