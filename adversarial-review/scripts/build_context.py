"""Run context-builder config, diff capture and hard gates; write the context file."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any, cast

from check_deletion_integrity import check_deletion_integrity
from normalize_diff import DiffPayload, parse_diff
from parse_config import parse_config
from verify_diff_capture import (
    verify_diff_capture,  # pyright: ignore[reportUnknownVariableType]
)

_DIFF_FLAGS = [
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--no-relative",
    "--submodule=short",
    "--src-prefix=a/",
    "--dst-prefix=b/",
]
_CONFIG_HINT = "`.adversarial-review.yaml`"


def _git(args: list[str]) -> str:
    cmd = ["git", "-c", "core.quotepath=false", *args]
    result = subprocess.run(  # nosec B603 B607
        cmd, capture_output=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def _read_run(run_path: Path) -> tuple[str, int]:
    try:
        run = json.loads(run_path.read_text())
        base_ref = run["base_ref"]
        round_num = run["current_round"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{run_path}: unreadable or missing field ({exc})") from exc
    if not isinstance(base_ref, str) or not base_ref or base_ref.startswith("-"):
        raise ValueError(f"{run_path}: invalid base_ref {base_ref!r}")
    if isinstance(round_num, bool) or not isinstance(round_num, int) or round_num < 1:
        raise ValueError(f"{run_path}: invalid current_round {round_num!r}")
    return base_ref, round_num


def _abort(mode: str, message: str) -> tuple[dict[str, Any], None]:
    return {"status": "abort", "failure_mode": mode, "message": message}, None


def _divergence_message(records: list[dict[str, Any]]) -> str:
    lines = "\n".join(
        f"  - {r['path']}: {r['reason']} — {r['detail']}" for r in records
    )
    return (
        "Diff capture is unreliable: the parsed diff does not match the working "
        f"tree for the following file(s):\n{lines}\n"
        "If the diverging file(s) are large, reduce `limits.max_diff_lines` in "
        f"{_CONFIG_HINT} or split the branch into smaller PRs — deterministic "
        "size-driven truncation will recur on every run. Otherwise, re-run "
        "/adversarial-review once to retry a transient capture error."
    )


def build(repo_root: str, run_dir: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    run_path = Path(run_dir)
    base_ref, round_num = _read_run(run_path / "run.json")
    config = parse_config(repo_root)
    diff_cmd = ["diff", *_DIFF_FLAGS]

    raw = _git([*diff_cmd, base_ref])
    if not raw.strip():
        return {
            "status": "empty",
            "message": f"Nothing to review — diff against '{base_ref}' is empty.",
        }, None

    offenders = check_deletion_integrity(base_ref)
    if offenders:
        listed = "\n".join(f"  - {p}" for p in offenders)
        return _abort(
            "FM-14",
            "Warning: the following files are shown as deleted in the diff but "
            "are present\nin the index (likely restored by a merge with the base "
            f"branch):\n{listed}\nRun `git rm <path>` for each and commit before "
            "re-running the review.",
        )

    def capture(text: str) -> tuple[DiffPayload, str | None, list[dict[str, Any]]]:
        payload = parse_diff(text, base_ref, round_num)
        names = [
            n
            for n in _git([*diff_cmd, "--name-only", base_ref]).splitlines()
            if n.strip()
        ]
        headers = len({ln for ln in text.splitlines() if ln.startswith("diff --git ")})
        mismatch = None
        if headers != len(names):
            mismatch = (
                f"diff captures {headers} file(s) but git diff --name-only "
                f"reports {len(names)}"
            )
        divergences = cast(
            "list[dict[str, Any]]",
            verify_diff_capture(cast("dict[str, Any]", payload), repo_root=repo_root),
        )
        return payload, mismatch, divergences

    payload, mismatch, divergences = capture(raw)
    if mismatch or divergences:
        raw = _git([*diff_cmd, base_ref])
        payload, mismatch, divergences = capture(raw)
        if mismatch:
            return _abort("FM-17", mismatch)
        if divergences:
            return _abort("FM-17", _divergence_message(divergences))

    files = len(payload["files"])
    lines = sum(len(h["content"]) for f in payload["files"] for h in f["hunks"])
    limits = config["limits"]
    max_files, max_lines = limits["max_changed_files"], limits["max_diff_lines"]
    if files > max_files or lines > max_lines:
        return _abort(
            "FM-3",
            f"Diff too large: {files} files / {lines} lines (limits: "
            f"max_changed_files={max_files}, max_diff_lines={max_lines}). "
            f"Reduce scope or increase limits in {_CONFIG_HINT}.",
        )

    globs = config["security_path_globs"]
    context = {"diff_payload": payload, "security_path_globs": globs}
    context_path = run_path / f"context-round-{round_num}.json"
    context_path.write_text(json.dumps(context, indent=1))
    return {
        "status": "ok",
        "context_path": str(context_path),
        "round": round_num,
        "files": files,
        "diff_lines": lines,
        "security_path_globs": globs,
        "log": [],
    }, context


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--run-dir", default=".adversarial-review")
    args = parser.parse_args(argv)
    try:
        os.chdir(args.repo_root)
        repo_root = _git(["rev-parse", "--show-toplevel"]).strip()
        os.chdir(repo_root)
        summary, _ = build(repo_root, args.run_dir)
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}))
        return 1
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
