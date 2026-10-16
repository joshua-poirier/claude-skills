"""Ticket-creation step for /epic-breakdown: creates each proposed ticket as a
GitHub issue, attaches it to the epic as a native sub-issue, and adds one
native "blocked by" link per declared blocker -- the shape dag.py reads
first. Unlike ticket-pickup's breakdown.py, which chains tasks linearly,
each ticket here carries its own (possibly empty) blocker list, so
independent tickets stay independent.

The whole payload is validated before anything is created, and the script
refuses to run against an epic that already has sub-issues, so re-running it
can't create a duplicate set. Output is one JSON line: `{"status":
"created", "issues": [...]}`, `{"status": "partial-failure", "issues":
[...], "error": ...}` (issues created before the failure, for manual
reconciliation), or `{"status": "failed", "error": ...}` with nothing
created."""

import json
import re
import sys
from collections.abc import Callable
from typing import Any, cast

import dag

_REPO_RE = dag._REPO_RE  # pyright: ignore[reportPrivateUsage]
_run_shell = dag._default_run_shell  # pyright: ignore[reportPrivateUsage]
_ISSUE_URL_RE = re.compile(r"/issues/(\d+)\s*$")


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(v, str) for v in cast(list[Any], value)
    )


def validate(tickets: Any) -> list[str]:
    """Blockers must reference a key listed earlier, which also rules out
    self-references and cycles."""
    if not isinstance(tickets, list) or not tickets:
        return ["tickets must be a non-empty list"]
    errors: list[str] = []
    seen: set[str] = set()
    for i, item in enumerate(cast(list[Any], tickets)):
        if not isinstance(item, dict):
            errors.append(f"ticket {i}: must be an object")
            continue
        t = cast(dict[str, Any], item)
        key = t.get("key")
        if not isinstance(key, str) or not key:
            errors.append(f"ticket {i}: missing key")
            continue
        if key in seen:
            errors.append(f"duplicate key {key}")
        # GitHub's caps; checked here so an oversize ticket fails before any create.
        for field, cap in (("title", 256), ("body", 65536)):
            value = t.get(field)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{key}: missing {field}")
            elif len(value) > cap:
                errors.append(f"{key}: {field} exceeds {cap} characters")
        # dag.py labels each child by its title's leading token.
        label = dag._LABEL_RE.match(str(t.get("title", "")))  # pyright: ignore[reportPrivateUsage]
        if not label or label.group(1) != key:
            errors.append(f"{key}: title must start with its key, e.g. '{key} — ...'")
        if not _is_str_list(t.get("labels", [])):
            errors.append(f"{key}: labels must be a list of strings")
        blockers = t.get("blocked_by", [])
        if not _is_str_list(blockers):
            errors.append(f"{key}: blocked_by must be a list of strings")
        elif len(set(blockers)) != len(blockers):
            errors.append(f"{key}: duplicate blocker")
        else:
            errors += [
                f"{key}: blocker {b} must be listed before it"
                for b in blockers
                if b not in seen
            ]
        seen.add(key)
    return errors


def create_tickets(
    repo: str,
    epic: int,
    tickets: list[dict[str, Any]],
    run_shell: Callable[[list[str]], str] = _run_shell,
) -> dict[str, Any]:
    errors = validate(tickets)
    if errors:
        return {"status": "failed", "error": "; ".join(errors)}
    if dag.fetch_sub_issues(epic, repo, run_shell):
        return {
            "status": "failed",
            "error": f"epic #{epic} already has sub-issues; "
            "reconcile them by hand instead of re-running",
        }

    created: list[dict[str, Any]] = []
    ids: dict[str, int] = {}
    try:
        for t in tickets:
            # --flag=value so a title/body starting with "-" can't parse as a flag.
            cmd = [
                "gh",
                "issue",
                "create",
                f"--repo={repo}",
                f"--title={t['title']}",
                f"--body={t['body']}",
            ]
            cmd += [f"--label={label}" for label in t.get("labels", [])]
            output = run_shell(cmd).strip()
            match = _ISSUE_URL_RE.search(output)
            if not match:
                raise RuntimeError(f"could not parse issue number from: {output!r}")
            number = int(match.group(1))
            created.append(
                {"key": t["key"], "number": number, "url": output.splitlines()[-1]}
            )
            # The sub-issue and dependency endpoints take database ids, not #numbers.
            ids[t["key"]] = int(
                run_shell(["gh", "api", f"repos/{repo}/issues/{number}", "--jq", ".id"])
            )
            run_shell(
                [
                    "gh",
                    "api",
                    "-X",
                    "POST",
                    f"repos/{repo}/issues/{epic}/sub_issues",
                    "-F",
                    f"sub_issue_id={ids[t['key']]}",
                ]
            )
            for blocker in t.get("blocked_by", []):
                run_shell(
                    [
                        "gh",
                        "api",
                        "-X",
                        "POST",
                        f"repos/{repo}/issues/{number}/dependencies/blocked_by",
                        "-F",
                        f"issue_id={ids[blocker]}",
                    ]
                )
    except Exception as exc:  # any failure after a create must report `created`
        if not created:
            return {"status": "failed", "error": str(exc)}
        return {"status": "partial-failure", "issues": created, "error": str(exc)}
    return {"status": "created", "issues": created}


def main(stdin: str | None = None) -> int:
    """Reads `{"repo": "owner/name", "epic": N, "tickets": [...]}` on stdin."""
    try:
        payload = json.loads(sys.stdin.read() if stdin is None else stdin)
        repo, epic = payload["repo"], payload["epic"]
        if not isinstance(repo, str) or not _REPO_RE.fullmatch(repo):
            raise ValueError(f"invalid repo: {repo!r}")
        if not isinstance(epic, int) or isinstance(epic, bool) or epic <= 0:
            raise ValueError(f"invalid epic: {epic!r}")
        result = create_tickets(repo, epic, payload["tickets"])
    except Exception as exc:  # never-crash backstop: always emit one JSON line
        result = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result))
    return 0 if result["status"] == "created" else 1


if __name__ == "__main__":
    sys.exit(main())
