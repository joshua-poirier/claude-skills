"""Build per-reviewer input JSON files from a context-round file."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, cast

REVIEWERS = ("generalist", "security", "iac", "iac_ci")

_GENERALIST_DIFF_KEYS = (
    "shared_symbols",
    "dependency_gaps",
    "ruff_format_failures",
    "stale_base_overlaps",
    "target_conflicts",
    "reference_files",
    "removed_symbol_callers",
)
_ATTR_STRIP = str.maketrans("", "", '"<>\n\r')


def strip_tags(text: str, *tags: str) -> str:
    """Remove opening/closing forms of every tag, case-insensitively, until stable.

    Whitespace, attribute and unterminated variants are removed too, matching
    read_repo_conventions._ENVELOPE_TAG; all tags share one pass so removing one
    cannot splice another back together.
    """
    names = "|".join(re.escape(t) for t in tags)
    pattern = re.compile(rf"<[\s/]*(?:{names})(?:[^>]*>)?", re.IGNORECASE)
    while True:
        stripped = pattern.sub("", text)
        if stripped == text:
            return text
        text = stripped


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _attr(value: str) -> str:
    return value.translate(_ATTR_STRIP)


def sanitize_pr_context(pr: dict[str, Any]) -> dict[str, Any]:
    """Truncate, tag-strip and envelope-wrap the PR title and body."""
    tags = ("untrusted_pr_title", "untrusted_pr_body")
    title = strip_tags(_text(pr.get("title")), *tags)
    body = strip_tags(_text(pr.get("body"))[:1500], *tags)
    return {
        **pr,
        "title": f"<untrusted_pr_title>{title}</untrusted_pr_title>",
        "body": f"<untrusted_pr_body>{body}</untrusted_pr_body>",
    }


def sanitize_skill_docs(docs: list[Any]) -> list[dict[str, Any]]:
    """Tag-strip and envelope-wrap each referenced skill doc's content."""
    out: list[dict[str, Any]] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        path = _attr(_text(doc.get("path")))
        content = strip_tags(_text(doc.get("content")), "untrusted_skill_doc")
        out.append(
            {
                **doc,
                "path": path,
                "content": (
                    f'<untrusted_skill_doc path="{path}">{content}'
                    "</untrusted_skill_doc>"
                ),
            }
        )
    return out


def sanitize_repo_conventions(rc: dict[str, Any]) -> dict[str, Any]:
    """Tag-strip and envelope-wrap the repo conventions content."""
    raw: Any = rc.get("path")
    paths: list[Any] = [raw] if isinstance(raw, str) else []
    if isinstance(raw, list):
        paths = cast("list[Any]", raw)
    joined = _attr(",".join(p for p in paths if isinstance(p, str)))
    content = strip_tags(_text(rc.get("content")), "untrusted_repo_conventions")
    return {
        **rc,
        "content": (
            f'<untrusted_repo_conventions path="{joined}">{content}'
            "</untrusted_repo_conventions>"
        ),
    }


def sanitize_ci_status(entries: list[Any]) -> list[dict[str, Any]]:
    """Truncate, tag-strip and envelope-wrap each CI entry's name and description."""

    def wrap(value: Any, limit: int) -> str:
        text = strip_tags(_text(value)[:limit], "untrusted_ci_text")
        return f"<untrusted_ci_text>{text}</untrusted_ci_text>"

    return [
        {
            **e,
            "name": wrap(e.get("name"), 200),
            "description": wrap(e.get("description"), 500),
        }
        for e in entries
        if isinstance(e, dict)
    ]


def _prior_issues(ledger: list[Any] | None, reviewer: str) -> list[Any]:
    entries: list[Any] = ledger if isinstance(ledger, list) else []
    return [
        e
        for e in entries
        if isinstance(e, dict)
        and e.get("status") == "open"
        and any(
            isinstance(s, dict)
            and cast("dict[str, Any]", s).get("reviewer") == reviewer
            for s in cast("list[Any]", e.get("sources") or [])
        )
    ]


def _build_one(
    reviewer: str,
    context: dict[str, Any],
    micro_diff_files: list[Any] | None,
    ledger: list[Any] | None,
    round_num: int,
) -> dict[str, Any]:
    payload = context["diff_payload"]
    diff_keys = ["base_ref", "round", "files", "acceptance_criteria"]
    if reviewer == "generalist":
        diff_keys += _GENERALIST_DIFF_KEYS
    elif reviewer == "iac":
        diff_keys.append("lifecycle_protection_removals")
    diff = {
        k: payload[k]
        for k in diff_keys
        if k in ("base_ref", "round", "files") or payload.get(k)
    }
    out: dict[str, Any] = {"diff": diff, "round": round_num}

    def put(key: str, value: Any) -> None:
        if value:
            out[key] = value

    put("changelog_inconsistencies", context.get("changelog_inconsistencies"))
    if round_num >= 2:
        put("prior_curated_issues_from_self", _prior_issues(ledger, reviewer))
    if reviewer in ("generalist", "security"):
        put("implementer_changes_this_round", micro_diff_files)
        rc = context.get("repo_conventions")
        put("repo_conventions", rc and sanitize_repo_conventions(rc))
    if reviewer == "generalist":
        pr = context.get("pr_context")
        put("pr_context", pr and sanitize_pr_context(pr))
        docs = context.get("referenced_skill_docs")
        put("referenced_skill_docs", docs and sanitize_skill_docs(docs))
        ci = context.get("ci_status")
        put("ci_status", ci and sanitize_ci_status(ci))
    elif reviewer == "security":
        out["security_path_globs"] = context["security_path_globs"]
    elif reviewer == "iac" and context.get("iac_prompt_modified"):
        out["review_mode"] = "prompt-content"
    elif reviewer == "iac_ci" and "iac_ci" in context.get(
        "prompt_modified_reviewers", []
    ):
        out["review_mode"] = "prompt-content"
    return out


def build_inputs(
    context: dict[str, Any],
    micro_diff_files: list[Any] | None,
    ledger: list[Any] | None,
    round_num: int,
    reviewers: list[str],
) -> dict[str, dict[str, Any]]:
    """Return the input object for each requested reviewer."""
    for name in reviewers:
        if name not in REVIEWERS:
            raise ValueError(f"unknown reviewer: {name}")
    return {
        name: _build_one(name, context, micro_diff_files, ledger, round_num)
        for name in reviewers
    }


def _read_optional(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def _run(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir)
    n: int = args.round
    if n < 1:
        raise ValueError("--round must be at least 1")
    reviewers = list(
        dict.fromkeys(r.strip() for r in args.reviewers.split(",") if r.strip())
    )
    if not reviewers:
        raise ValueError("--reviewers must name at least one reviewer")
    context = json.loads((run_dir / f"context-round-{n}.json").read_text())
    micro: list[Any] | None = None
    if n >= 2:
        data = _read_optional(run_dir / f"implementer-micro-diff-round-{n - 1}.json")
        micro = (
            cast("dict[str, Any]", data).get("files")
            if isinstance(data, dict)
            else None
        )
    ledger = _read_optional(run_dir / "ledger.json")
    inputs = build_inputs(context, micro, ledger, n, reviewers)
    out_dir = run_dir / "inputs" / f"round-{n}"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for name, obj in inputs.items():
        path = (out_dir / f"{name}.json").resolve()
        path.write_text(json.dumps(obj, indent=1))
        paths[name] = str(path)
    return {"status": "ok", "inputs": paths}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("reviewers")
    p.add_argument("--run-dir", required=True)
    p.add_argument("--round", type=int, required=True)
    p.add_argument("--reviewers", required=True)
    try:
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:
            raise ValueError("invalid arguments") from exc
        result = _run(args)
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
