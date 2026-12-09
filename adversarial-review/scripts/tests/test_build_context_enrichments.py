import json
import subprocess  # nosec B404
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import build_context
import changelog_checker
import check_lifecycle_protection_removal
import check_python_dependencies
import check_ruff_format
import check_stale_base_overlap
import check_target_conflict
import ci_status
import detect_skill_references
import discover_reference_files
import extract_acceptance_criteria
import normalize_diff
import pytest
import read_repo_conventions
import removed_symbol_callers

NESTED = {
    "acceptance_criteria",
    "shared_symbols",
    "dependency_gaps",
    "lifecycle_protection_removals",
    "ruff_format_failures",
    "stale_base_overlaps",
    "target_conflicts",
    "reference_files",
    "removed_symbol_callers",
}
TOP = {
    "changelog_inconsistencies",
    "referenced_skill_docs",
    "pr_context",
    "ci_status",
    "repo_conventions",
}
HELPERS: list[tuple[ModuleType, str, str]] = [
    (extract_acceptance_criteria, "get_acceptance_criteria", "acceptance_criteria"),
    (normalize_diff, "extract_shared_symbols", "shared_symbols"),
    (check_python_dependencies, "check_python_dependencies", "dependency_gaps"),
    (
        check_lifecycle_protection_removal,
        "check_lifecycle_protection_removal",
        "lifecycle_protection_removals",
    ),
    (check_ruff_format, "check_ruff_format", "ruff_format_failures"),
    (check_stale_base_overlap, "check_stale_base_overlap", "stale_base_overlaps"),
    (check_target_conflict, "check_target_conflict", "target_conflicts"),
    (discover_reference_files, "discover_reference_files", "reference_files"),
    (removed_symbol_callers, "find_removed_symbol_callers", "removed_symbol_callers"),
    (changelog_checker, "run_changelog_checks", "changelog_inconsistencies"),
    (ci_status, "get_ci_status", "ci_status"),
    (read_repo_conventions, "read_repo_conventions", "repo_conventions"),
]
CONFIG = {"ruff_format_autofix": True, "conventions": {"docs": ["CONVENTIONS.md"]}}
PR = {"number": 7, "title": "T", "body": "B", "state": "OPEN"}
REAL_RUN = subprocess.run


def git(*args: str) -> str:
    return REAL_RUN(["git", *args], capture_output=True, text=True, check=True).stdout


def fake_git(args: list[str]) -> str:
    return "msgs" if args[0] == "log" else git(*args)


def const(value: Any) -> Callable[..., Any]:
    def fn(*_a: Any, **_k: Any) -> Any:
        return value

    return fn


def enrich(
    root: Path,
    payload: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    mode: str = "apply",
) -> tuple[dict[str, Any], list[str], list[str]]:
    context: dict[str, Any] = {"diff_payload": payload or {"files": [{"path": "a.py"}]}}
    log: list[str] = []
    fn = vars(build_context)["_enrich"]
    keys = fn(
        context,
        "RAW",
        CONFIG if config is None else config,
        str(root),
        mode,
        "origin/main",
        log,
    )
    return context, keys, log


class Run:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, cmd: list[str], **kw: Any) -> Any:
        self.calls.append((cmd, kw))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def completed(code: int, out: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, out, "")


def pr_run(state: str = "OPEN") -> Run:
    return Run(completed(0, json.dumps({**PR, "state": state})))


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    git("init", "-q", str(tmp_path))
    for mod, name, _key in HELPERS:
        monkeypatch.setattr(mod, name, const(["x"]))
    monkeypatch.setattr(
        extract_acceptance_criteria, "extract_linked_issue_number", const(5)
    )
    monkeypatch.setattr(detect_skill_references, "detect_skill_references", const([]))
    monkeypatch.setattr(build_context, "_git", fake_git)
    monkeypatch.setattr(build_context.subprocess, "run", pr_run())


def set_helper(
    monkeypatch: pytest.MonkeyPatch, key: str, fn: Callable[..., Any]
) -> None:
    mod, name, _ = next(h for h in HELPERS if h[2] == key)
    monkeypatch.setattr(mod, name, fn)


def test_placement_of_every_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a/skills/foo").mkdir(parents=True)
    (tmp_path / "a/skills/foo/SKILL.md").write_text("doc\n")
    monkeypatch.setattr(
        detect_skill_references, "detect_skill_references", const(["foo"])
    )
    context, keys, _ = enrich(tmp_path)
    assert set(context["diff_payload"]) == NESTED | {"files"}
    assert set(context) == TOP | {"diff_payload"}
    assert context["referenced_skill_docs"] == [
        {"path": "a/skills/foo/SKILL.md", "content": "doc\n"}
    ]
    assert keys == sorted(NESTED | TOP)


@pytest.mark.parametrize("empty", [[], {}, None])
def test_empty_result_omits_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, empty: Any
) -> None:
    for _mod, _name, key in HELPERS:
        set_helper(monkeypatch, key, const(empty))
    monkeypatch.setattr(build_context.subprocess, "run", Run(completed(1)))
    context, keys, _ = enrich(tmp_path)
    present = (set(context) | set(context["diff_payload"])) - {"files"}
    assert present == {"diff_payload"} | ({"ci_status"} if empty == [] else set())
    assert keys == (["ci_status"] if empty == [] else [])


def test_raising_helper_logged_and_others_continue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("boom")

    set_helper(monkeypatch, "dependency_gaps", boom)
    context, keys, log = enrich(tmp_path)
    assert "dependency_gaps" not in context["diff_payload"]
    assert "dependency_gaps" not in keys
    assert "[dependency_gaps] error: boom — skipping enrichment" in log
    assert "shared_symbols" in context["diff_payload"]
    assert "ruff_format_failures" in context["diff_payload"]
    assert "repo_conventions" in context


def test_ci_status_empty_kept_none_omitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_helper(monkeypatch, "ci_status", const([]))
    context, _, _ = enrich(tmp_path)
    assert context["ci_status"] == []
    set_helper(monkeypatch, "ci_status", const(None))
    context, _, _ = enrich(tmp_path)
    assert "ci_status" not in context


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("apply", True),
        ("dry-run", False),
        ("aply", False),
        ("Dry-Run", False),
        ("", False),
        (3, False),
    ],
)
def test_autofix_by_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: Any, expected: bool
) -> None:
    seen: list[bool] = []

    def fake(_p: Any, repo_root: str, autofix: bool) -> list[str]:
        seen.append(autofix)
        return []

    set_helper(monkeypatch, "ruff_format_failures", fake)
    _, _, log = enrich(tmp_path, mode=mode)
    assert seen == [expected]
    logged = [line for line in log if "autofix disabled" in line]
    assert len(logged) == (0 if mode in ("apply", "dry-run") else 1)
    assert all(repr(mode) in line for line in logged)


def test_pr_context_open_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = pr_run()
    monkeypatch.setattr(build_context.subprocess, "run", run)
    context, _, log = enrich(tmp_path)
    assert context["pr_context"] == {"number": 7, "title": "T", "body": "B"}
    assert "[context-builder] Step 9e: pr_context fetched PR #7" in log
    cmd, kw = run.calls[0]
    assert cmd == ["gh", "pr", "view", "--json", "number,title,body,state"]
    assert kw["timeout"] == 5
    assert kw["cwd"] == str(tmp_path)


def test_pr_context_nonzero_exit_omitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_context.subprocess, "run", Run(completed(1)))
    context, _, log = enrich(tmp_path)
    assert "pr_context" not in context
    assert "[context-builder] Step 9e: pr_context omitted — gh exited 1" in log


def test_pr_context_merged_omitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_context.subprocess, "run", pr_run("MERGED"))
    context, _, log = enrich(tmp_path)
    assert "pr_context" not in context
    assert "[context-builder] Step 9e: pr_context omitted — PR state is MERGED" in log


@pytest.mark.parametrize(
    "result",
    [
        subprocess.TimeoutExpired("gh", 5),
        OSError("no gh"),
        completed(0, "not json"),
    ],
)
def test_pr_context_failures_never_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: Any
) -> None:
    run = Run(result)
    monkeypatch.setattr(build_context.subprocess, "run", run)
    context, _, log = enrich(tmp_path)
    assert "pr_context" not in context
    assert any(line.startswith("[pr_context] error: ") for line in log)
    assert run.calls[0][1]["cwd"] == str(tmp_path)


def _skill(root: Path, rel: str, text: str) -> None:
    path = root / rel / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(text)


def test_referenced_skill_docs_capped_and_excludes_diff_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _skill(tmp_path, "a/skills/foo", "".join(f"l{i}\n" for i in range(600)))
    _skill(tmp_path, "a/skills/bar", "bar\n")
    monkeypatch.setattr(
        detect_skill_references, "detect_skill_references", const(["bar", "foo"])
    )
    payload = {"files": [{"path": "a/skills/bar/SKILL.md"}]}
    context, _, log = enrich(tmp_path, payload)
    docs = context["referenced_skill_docs"]
    assert [d["path"] for d in docs] == ["a/skills/foo/SKILL.md"]
    lines = docs[0]["content"].split("\n")
    assert len(lines) == 501
    assert lines[499] == "l499"
    assert lines[-1] == "...(truncated, 600 lines total)"
    assert (
        "[skill-reference-detect] referenced_skill_docs fetched 1 skill(s): foo" in log
    )


def test_ambiguous_skill_name_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _skill(tmp_path, "a/skills/foo", "1")
    _skill(tmp_path, "b/skills/foo", "2")
    _skill(tmp_path, ".venv/lib/skills/bar", "3")
    _skill(tmp_path, "node_modules/x/skills/bar", "4")
    _skill(tmp_path, "c/skills/bar", "5")
    (tmp_path / ".gitignore").write_text(".venv/\nnode_modules/\n")
    seen: list[dict[str, str]] = []

    def fake(_p: Any, skill_map: dict[str, str]) -> list[str]:
        seen.append(skill_map)
        return ["foo", "bar"] if "foo" in skill_map else ["bar"]

    monkeypatch.setattr(detect_skill_references, "detect_skill_references", fake)
    context, _, log = enrich(tmp_path)
    assert seen == [{"bar": "c/skills/bar/SKILL.md"}]
    assert (
        "[skill-reference-detect] ambiguous skill name 'foo' "
        "(a/skills/foo/SKILL.md, b/skills/foo/SKILL.md) — excluded from skill_map"
    ) in log
    assert [d["path"] for d in context["referenced_skill_docs"]] == [
        "c/skills/bar/SKILL.md"
    ]


def test_nested_worktree_does_not_make_skills_ambiguous(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _skill(tmp_path, "a/skills/foo", "doc\n")
    (tmp_path / ".gitignore").write_text(".worktrees/\n")
    c = ["-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    git(*c, "add", "-A")
    git(*c, "commit", "-qm", "init")
    git(*c, "worktree", "add", "-q", str(tmp_path / ".worktrees/feat"))
    monkeypatch.setattr(
        detect_skill_references, "detect_skill_references", const(["foo"])
    )
    context, _, log = enrich(tmp_path)
    assert [d["path"] for d in context["referenced_skill_docs"]] == [
        "a/skills/foo/SKILL.md"
    ]
    assert not any("ambiguous" in line for line in log)


def test_unreadable_skill_file_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _skill(tmp_path, "a/skills/foo", "x")
    (tmp_path / "a/skills/foo/SKILL.md").write_bytes(b"\xff\xfe")
    monkeypatch.setattr(
        detect_skill_references, "detect_skill_references", const(["foo"])
    )
    context, _, log = enrich(tmp_path)
    assert "referenced_skill_docs" not in context
    assert (
        "[skill-reference-detect] could not read a/skills/foo/SKILL.md — "
        "skipping this entry"
    ) in log


def test_acceptance_criteria_skipped_without_issue_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        extract_acceptance_criteria, "extract_linked_issue_number", const(None)
    )
    context, _, log = enrich(tmp_path)
    assert "acceptance_criteria" not in context["diff_payload"]
    assert not any("acceptance_criteria" in line for line in log)


def test_missing_config_key_logged_not_raised(tmp_path: Path) -> None:
    context, _, log = enrich(tmp_path, config={})
    assert (
        "[ruff_format_failures] error: 'ruff_format_autofix' — skipping enrichment"
        in log
    )
    assert "[repo_conventions] error: 'conventions' — skipping enrichment" in log
    assert "shared_symbols" in context["diff_payload"]


@pytest.mark.parametrize(
    ("extra", "mode"),
    [
        ({}, ""),
        ({"mode": "apply"}, "apply"),
        ({"mode": "dry-run"}, "dry-run"),
        ({"mode": 3}, ""),
    ],
)
def test_read_run_mode(tmp_path: Path, extra: dict[str, Any], mode: str) -> None:
    run = tmp_path / "run.json"
    run.write_text(json.dumps({"base_ref": "main", "current_round": 1, **extra}))
    assert vars(build_context)["_read_run"](run) == ("main", 1, mode)


def test_build_summary_lists_enrichments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .test_build_context import Env

    env = Env(tmp_path)
    run = tmp_path / ".adversarial-review"
    run.mkdir()
    (run / "run.json").write_text(
        json.dumps({"base_ref": "origin/main", "current_round": 1})
    )
    monkeypatch.setattr(build_context, "_git", env.git)
    monkeypatch.setattr(build_context, "check_deletion_integrity", const([]))
    monkeypatch.setattr(
        build_context,
        "parse_config",
        const(
            {
                "limits": env.limits,
                "security_path_globs": [],
                "architecture": env.architecture,
            }
        ),
    )
    monkeypatch.setattr(build_context, "parse_diff", env.parse)
    monkeypatch.setattr(build_context, "verify_diff_capture", env.verify)

    def fake(context: dict[str, Any], *_a: Any) -> list[str]:
        context["pr_context"] = {"number": 1}
        return ["pr_context"]

    monkeypatch.setitem(vars(build_context), "_enrich", fake)
    summary, context = env.build()
    assert summary["enrichments"] == ["pr_context"]
    assert context is not None
    assert context["pr_context"] == {"number": 1}


def test_ruff_autofix_runs_after_every_other_enrichment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []

    def recorder(key: str) -> Callable[..., Any]:
        def fn(*_a: Any, **_k: Any) -> Any:
            order.append(key)
            return ["x"]

        return fn

    for _mod, _name, key in HELPERS:
        set_helper(monkeypatch, key, recorder(key))

    def gh(*a: Any, **k: Any) -> Any:
        order.append("pr_context")
        return pr_run()(*a, **k)

    monkeypatch.setattr(build_context.subprocess, "run", gh)
    enrich(tmp_path)
    assert order[-1] == "ruff_format_failures"
    assert "pr_context" in order[:-1]
    assert len(order) == len(set(order))


def test_symlinked_skill_doc_outside_repo_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = tmp_path / "outside" / "secret.txt"
    secret.parent.mkdir()
    secret.write_text("TOP SECRET\n")
    repo = tmp_path / "repo"
    link = repo / "a" / "skills" / "foo" / "SKILL.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(secret)
    monkeypatch.setattr(
        detect_skill_references, "detect_skill_references", const(["foo"])
    )
    context, _, log = enrich(repo)
    assert "referenced_skill_docs" not in context
    assert any("skipped a/skills/foo/SKILL.md" in ln for ln in log)
