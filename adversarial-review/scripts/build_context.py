"""Run context-builder config, diff capture and hard gates; write the context file."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from check_deletion_integrity import check_deletion_integrity
from detect_iac import detect_iac, detect_iac_prompt_modified
from detect_iac_ci import detect_iac_ci
from detect_prompt_modified import (
    AGENT_PROMPT_PATHS,
    DEFENSE_ANCHOR_PHRASES,
    detect_prompt_defense_missing,
    detect_prompt_modified,
)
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
_REVIEWER_NAMES = {"generalist", "security", "architecture", "iac", "iac_ci"}
_BACKTICK_SPAN = re.compile(r"`([^`\n]+)`")
_MD_LINK = re.compile(r"\[([^\]\n]*)\]\([^)\n]*\)")
_CODE_EXTENSIONS = (
    ".py .ts .tsx .js .jsx .go .rs .java .rb .kt .swift .cpp .c .h .hpp .scala "
    ".sql .yml .yaml .toml .json"
).split()
_GLOB_CHARS = set("*?[{")
_SKILL_DOC_LINE_CAP = 500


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


def _read_run(run_path: Path) -> tuple[str, int, str]:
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
    mode: object = run.get("mode")
    return base_ref, round_num, mode if isinstance(mode, str) else ""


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


def discover_architecture_docs(
    repo_root: str, patterns: list[str]
) -> tuple[list[dict[str, str]], list[str]]:
    root = Path(repo_root)
    resolved_root = root.resolve()
    log: list[str] = []
    found: dict[str, Path] = {}
    for pattern in patterns:
        if pattern.startswith("/") or ".." in pattern.split("/"):
            log.append(
                f"[context-builder] Step 6: skipped architecture doc pattern "
                f"{pattern}: outside repo"
            )
            continue
        # Python 3.12 yields only directories for a trailing "**".
        glob = f"{pattern}/*" if pattern.endswith("/**") else pattern
        try:
            hits = list(root.glob(glob))
        except (ValueError, NotImplementedError, OSError) as exc:
            log.append(
                f"[context-builder] Step 6: skipped architecture doc pattern "
                f"{pattern}: {exc}"
            )
            continue
        for hit in hits:
            if not hit.is_file():
                continue
            rel = hit.relative_to(root).as_posix()
            if hit.resolve().is_relative_to(resolved_root):
                found[rel] = hit
            else:
                log.append(
                    f"[context-builder] Step 6: skipped architecture doc {rel}: "
                    "resolves outside repo"
                )
    docs: list[dict[str, str]] = []
    for rel in sorted(found):
        try:
            docs.append({"path": rel, "content": found[rel].read_text("utf-8")})
        except (OSError, UnicodeDecodeError) as exc:
            log.append(
                f"[context-builder] Step 6: skipped unreadable architecture doc "
                f"{rel}: {exc}"
            )
    return docs, log


def _strip_token(token: str) -> str:
    prev = None
    while token != prev:
        prev = token
        token = token.strip("(),;:\"'`<>\u201c\u201d\u2018\u2019")
        body = token.rstrip(".?!")
        token = token.rstrip(".") if _GLOB_CHARS & set(body) else body
        for mark in ("**", "__"):
            inner = token[2:-2]
            wrapped = token.startswith(mark) and token.endswith(mark)
            if wrapped and "/" in inner and inner[0] not in "/*":
                token = inner
    return token


def _is_generic_glob(token: str) -> bool:
    leading = 0
    for seg in token.removeprefix("./").split("/"):
        if _GLOB_CHARS & set(seg):
            break
        leading += 1
    return leading < 2


def derive_scope_map(
    docs: list[dict[str, str]], path_globs: list[str]
) -> tuple[list[str], list[str]]:
    scope: list[str] = []
    rejected: list[str] = []
    seen: set[str] = set()
    for doc in docs:
        content = doc["content"]
        bare = _MD_LINK.sub(r"\1", _BACKTICK_SPAN.sub(" ", content)).split()
        spans = [t for span in _BACKTICK_SPAN.findall(content) for t in span.split()]
        candidates = spans + [_strip_token(t) for t in bare]
        for token in candidates:
            if token in seen:
                continue
            seen.add(token)
            if "://" in token or token.startswith("/"):
                continue
            parts = token.split("/")
            if "*" in token or "?" in token:
                if _is_generic_glob(token):
                    rejected.append(token)
                else:
                    scope.append(token)
            elif "/" not in token:
                continue
            elif token.endswith("/"):
                if len(parts) >= 3 and all(parts[:-1]):
                    scope.append(token + "**")
            elif all(parts) and token.endswith(tuple(_CODE_EXTENSIONS)):
                scope.append(token)
    return list(dict.fromkeys([*scope, *path_globs])), rejected


def _prompt_contents(repo_root: str, names: list[str]) -> dict[str, str]:
    contents: dict[str, str] = {}
    for name in names:
        try:
            contents[name] = (Path(repo_root) / AGENT_PROMPT_PATHS[name]).read_text(
                "utf-8"
            )
        except (OSError, UnicodeDecodeError):
            continue
    return contents


def _pr_context(repo_root: str, log: list[str]) -> dict[str, Any] | None:
    result = subprocess.run(  # nosec B603 B607
        ["gh", "pr", "view", "--json", "number,title,body,state"],
        capture_output=True,
        text=True,
        timeout=5,
        cwd=repo_root,
    )
    step = "[context-builder] Step 9e: pr_context"
    if result.returncode != 0:
        log.append(f"{step} omitted — gh exited {result.returncode}")
        return None
    pr = json.loads(result.stdout)
    if pr["state"] != "OPEN":
        log.append(f"{step} omitted — PR state is {pr['state']}")
        return None
    log.append(f"{step} fetched PR #{pr['number']}")
    return {k: pr[k] for k in ("number", "title", "body")}


def _referenced_skill_docs(
    payload: dict[str, Any], repo_root: str, log: list[str]
) -> list[dict[str, str]]:
    from detect_skill_references import (
        detect_skill_references,  # pyright: ignore[reportUnknownVariableType]
    )

    tag = "[skill-reference-detect]"
    root = Path(repo_root)
    resolved_root = root.resolve()
    # git ls-files honours .gitignore and never descends into nested worktrees.
    listing = _git(
        [
            "-C",
            repo_root,
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            ":(glob)**/skills/*/SKILL.md",
        ]
    )
    found: dict[str, list[str]] = {}
    for rel in sorted(set(filter(None, listing.split("\0")))):
        hit = root / rel
        if hit.is_symlink() or not hit.resolve().is_relative_to(resolved_root):
            log.append(f"{tag} skipped {rel}: symlink or outside repo")
            continue
        found.setdefault(hit.parent.name, []).append(rel)
    skill_map: dict[str, str] = {}
    for name, paths in found.items():
        if len(paths) > 1:
            log.append(
                f"{tag} ambiguous skill name '{name}' ({', '.join(paths)}) — "
                "excluded from skill_map"
            )
        else:
            skill_map[name] = paths[0]
    in_diff = {f["path"] for f in payload["files"]}
    docs: list[dict[str, str]] = []
    names: list[str] = []
    for name in detect_skill_references(payload, skill_map):
        path = skill_map[name]
        if path in in_diff:
            continue
        try:
            text = (root / path).read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            log.append(f"{tag} could not read {path} — skipping this entry")
            continue
        lines = text.splitlines()
        if len(lines) > _SKILL_DOC_LINE_CAP:
            total = len(lines)
            lines = [
                *lines[:_SKILL_DOC_LINE_CAP],
                f"...(truncated, {total} lines total)",
            ]
            text = "\n".join(lines)
        docs.append({"path": path, "content": text})
        names.append(name)
    if docs:
        log.append(
            f"{tag} referenced_skill_docs fetched {len(docs)} skill(s): "
            + ", ".join(names)
        )
    return docs


def _enrich(
    context: dict[str, Any],
    raw_diff: str,
    config: dict[str, Any],
    repo_root: str,
    mode: str,
    base_ref: str,
    log: list[str],
) -> list[str]:
    payload = context["diff_payload"]

    def acceptance_criteria() -> Any:
        from extract_acceptance_criteria import (
            extract_linked_issue_number,
            get_acceptance_criteria,
        )

        number = extract_linked_issue_number(
            _git(["log", f"{base_ref}..HEAD", "--pretty=%B"])
        )
        return None if number is None else get_acceptance_criteria(number)

    def shared_symbols() -> Any:
        from normalize_diff import extract_shared_symbols

        return extract_shared_symbols(payload)

    def dependency_gaps() -> Any:
        from check_python_dependencies import (
            check_python_dependencies,  # pyright: ignore[reportUnknownVariableType]
        )

        return check_python_dependencies(payload)  # pyright: ignore[reportUnknownVariableType]

    def lifecycle_protection_removals() -> Any:
        from check_lifecycle_protection_removal import (
            check_lifecycle_protection_removal,  # pyright: ignore[reportUnknownVariableType]
        )

        return check_lifecycle_protection_removal(raw_diff)  # pyright: ignore[reportUnknownVariableType]

    def ruff_format_failures() -> Any:
        from check_ruff_format import (
            check_ruff_format,  # pyright: ignore[reportUnknownVariableType]
        )

        autofix = config["ruff_format_autofix"]
        if autofix and mode not in ("apply", "dry-run"):
            log.append(
                f"[ruff_format_failures] autofix disabled — unknown run mode {mode!r}"
            )
        return check_ruff_format(  # pyright: ignore[reportUnknownVariableType]
            payload,
            repo_root=repo_root,
            autofix=autofix and mode == "apply",
        )

    def stale_base_overlaps() -> Any:
        from check_stale_base_overlap import (
            check_stale_base_overlap,  # pyright: ignore[reportUnknownVariableType]
        )

        return check_stale_base_overlap(payload, base_ref)  # pyright: ignore[reportUnknownVariableType]

    def target_conflicts() -> Any:
        from check_target_conflict import (
            check_target_conflict,  # pyright: ignore[reportUnknownVariableType]
        )

        return check_target_conflict(  # pyright: ignore[reportUnknownVariableType]
            payload,
            config_path=f"{repo_root}/.adversarial-review.yaml",
            repo_root=repo_root,
        )

    def reference_files() -> Any:
        from discover_reference_files import (
            discover_reference_files,  # pyright: ignore[reportUnknownVariableType]
        )

        return discover_reference_files(payload, repo_root=repo_root)  # pyright: ignore[reportUnknownVariableType]

    def removed_symbol_callers() -> Any:
        from removed_symbol_callers import (
            find_removed_symbol_callers,  # pyright: ignore[reportUnknownVariableType]
        )

        return find_removed_symbol_callers(  # pyright: ignore[reportUnknownVariableType]
            raw_diff,
            repo_root=repo_root,
            changed_paths={f["path"] for f in payload["files"] if f.get("path")},
        )

    def changelog_inconsistencies() -> Any:
        from changelog_checker import run_changelog_checks

        return run_changelog_checks([f["path"] for f in payload["files"]])

    def referenced_skill_docs() -> Any:
        return _referenced_skill_docs(payload, repo_root, log)

    def pr_context() -> Any:
        return _pr_context(repo_root, log)

    def ci_status() -> Any:
        from ci_status import (
            get_ci_status,  # pyright: ignore[reportUnknownVariableType]
        )

        return get_ci_status(repo_root=repo_root)  # pyright: ignore[reportUnknownVariableType]

    def repo_conventions() -> Any:
        from read_repo_conventions import (
            read_repo_conventions,  # pyright: ignore[reportUnknownVariableType]
        )

        return read_repo_conventions(  # pyright: ignore[reportUnknownVariableType]
            repo_root=repo_root, docs=config["conventions"]["docs"]
        )

    table: list[tuple[Callable[[], Any], dict[str, Any]]] = [
        (acceptance_criteria, payload),
        (shared_symbols, payload),
        (dependency_gaps, payload),
        (lifecycle_protection_removals, payload),
        (stale_base_overlaps, payload),
        (target_conflicts, payload),
        (reference_files, payload),
        (removed_symbol_callers, payload),
        (changelog_inconsistencies, context),
        (referenced_skill_docs, context),
        (pr_context, context),
        (ci_status, context),
        (repo_conventions, context),
        (ruff_format_failures, payload),
    ]
    set_keys: set[str] = set()
    for fn, target in table:
        key = fn.__name__
        try:
            result = fn()
        except Exception as exc:
            log.append(f"[{key}] error: {exc} — skipping enrichment")
            continue
        if result or (key == "ci_status" and result == []):
            target[key] = result
            set_keys.add(key)
    return sorted(set_keys)


def build(repo_root: str, run_dir: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    run_path = Path(run_dir)
    base_ref, round_num, mode = _read_run(run_path / "run.json")
    config = parse_config(repo_root)
    diff_cmd = ["diff", *_DIFF_FLAGS]

    try:
        merge_base = _git(["merge-base", base_ref, "HEAD"]).strip()
    except RuntimeError as exc:
        raise RuntimeError(
            f"cannot find merge-base of '{base_ref}' and HEAD; fetch more history "
            f"(git fetch --deepen / --unshallow) or check base_ref ({exc})"
        ) from exc

    raw = _git([*diff_cmd, merge_base])
    if not raw.strip():
        return {
            "status": "empty",
            "message": f"Nothing to review — diff against '{base_ref}' is empty.",
        }, None

    offenders = check_deletion_integrity(merge_base)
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
        payload = parse_diff(text, merge_base, round_num)
        names = [
            n
            for n in _git([*diff_cmd, "--name-only", merge_base]).splitlines()
            if n.strip()
        ]
        headers = len({ln for ln in text.split("\n") if ln.startswith("diff --git ")})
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
        raw = _git([*diff_cmd, merge_base])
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
    modified = detect_prompt_modified(payload, AGENT_PROMPT_PATHS)
    prompt_defense_missing = sorted(
        detect_prompt_defense_missing(
            modified,
            DEFENSE_ANCHOR_PHRASES,
            _prompt_contents(repo_root, modified),
        )
    )
    arch = config["architecture"]
    docs, log = discover_architecture_docs(repo_root, arch["docs"])
    scope_map, rejected = derive_scope_map(docs, arch["path_globs"])
    if rejected:
        line = "[context-builder] Step 7: rejected generic glob token(s): " + ", ".join(
            rejected
        )
        if not scope_map:
            line += (
                " — scope map empty, architecture will be skipped; set "
                "architecture.path_globs to restore coverage"
            )
        log.append(line)
    detected = {
        "iac_detected": detect_iac(payload),
        "iac_prompt_modified": detect_iac_prompt_modified(payload),
        "iac_ci_detected": detect_iac_ci(payload),
        "prompt_modified_reviewers": [n for n in modified if n in _REVIEWER_NAMES],
        "prompt_defense_missing": prompt_defense_missing,
    }
    context = {
        "diff_payload": payload,
        "security_path_globs": globs,
        **detected,
        "architecture_docs": docs,
        "architecture_scope_map": scope_map,
    }
    enrichments = _enrich(context, raw, config, repo_root, mode, base_ref, log)
    context_path = run_path / f"context-round-{round_num}.json"
    context_path.write_text(json.dumps(context, indent=1))
    return {
        "status": "ok",
        "context_path": str(context_path),
        "round": round_num,
        "files": files,
        "diff_lines": lines,
        "security_path_globs": globs,
        **detected,
        "architecture_scope_map": scope_map,
        "architecture_docs_count": len(docs),
        "enrichments": enrichments,
        "log": log,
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
