import json
import os
import subprocess  # nosec B404
from collections.abc import Callable
from pathlib import Path
from typing import Any

import build_context
import pytest
from detect_prompt_modified import AGENT_PROMPT_PATHS, DEFENSE_ANCHOR_PHRASES

BASE = "origin/main"
LIMITS = {"max_changed_files": 50, "max_diff_lines": 3000}
GLOBS = ["auth/**"]
DIVERGENCE = [{"path": "a.py", "reason": "content-mismatch", "detail": "line 3"}]
FM17_TAIL = (
    "\nIf the diverging file(s) are large, reduce `limits.max_diff_lines` in "
    "`.adversarial-review.yaml` or split the branch into smaller PRs — "
    "deterministic size-driven truncation will recur on every run. Otherwise, "
    "re-run /adversarial-review once to retry a transient capture error."
)


def _no_offenders(_base: str) -> list[str]:
    return []


def _no_enrichments(*_a: object) -> list[str]:
    return []


def _offenders(_base: str) -> list[str]:
    return ["a.py", "b.py"]


def _raw(*paths: str) -> str:
    return "".join(f"diff --git a/{p} b/{p}\n" for p in paths)


def _payload(*counts: int) -> dict[str, Any]:
    files = [
        {"path": f"f{i}.py", "hunks": [{"content": ["x"] * n}]}
        for i, n in enumerate(counts)
    ]
    return {"base_ref": BASE, "round": 2, "files": files}


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.root = str(tmp_path)
        self.run_dir = str(tmp_path / ".adversarial-review")
        self.raw = _raw("a.py", "b.py")
        self.names = "a.py\nb.py\n"
        self.raws: list[str] | None = None
        self.limits: dict[str, int] = dict(LIMITS)
        self.payload: dict[str, Any] = _payload(2, 3)
        self.verify_results: list[list[dict[str, str]]] = [[]]
        self.parsed: list[str] = []
        self.parse_bases: list[str] = []
        self.verify_calls = 0
        self.git_calls: list[list[str]] = []
        self.architecture: dict[str, list[str]] = {"docs": [], "path_globs": []}

    def git(self, args: list[str]) -> str:
        self.git_calls.append(args)
        if args[0] == "rev-parse":
            return self.root + "\n"
        if args[0] == "merge-base":
            return "deadbeef\n"
        if "--name-only" in args:
            return self.names
        for flag in (
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--no-relative",
            "--submodule=short",
            "--src-prefix=a/",
            "--dst-prefix=b/",
        ):
            assert flag in args
        if self.raws is not None:
            return self.raws.pop(0) if len(self.raws) > 1 else self.raws[0]
        return self.raw

    def parse(self, raw: str, base_ref: str, round: int) -> dict[str, Any]:
        self.parsed.append(raw)
        self.parse_bases.append(base_ref)
        return self.payload

    def verify(
        self, payload: dict[str, Any], repo_root: str | None = None
    ) -> list[dict[str, str]]:
        self.verify_calls += 1
        i = min(self.verify_calls, len(self.verify_results)) - 1
        return self.verify_results[i]

    def build(self) -> tuple[dict[str, Any], dict[str, Any] | None]:
        return build_context.build(self.root, self.run_dir)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    e = Env(tmp_path)
    run = tmp_path / ".adversarial-review"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"base_ref": BASE, "current_round": 2}))
    monkeypatch.setattr(build_context, "_git", e.git)
    monkeypatch.setattr(build_context, "check_deletion_integrity", _no_offenders)

    def config(_root: str) -> dict[str, Any]:
        return {
            "limits": e.limits,
            "security_path_globs": GLOBS,
            "architecture": e.architecture,
        }

    monkeypatch.setattr(build_context, "parse_config", config)
    monkeypatch.setitem(vars(build_context), "_enrich", _no_enrichments)
    monkeypatch.setattr(build_context, "parse_diff", e.parse)
    monkeypatch.setattr(build_context, "verify_diff_capture", e.verify)
    return e


def test_ok_writes_context_and_counts(env: Env) -> None:
    summary, context = env.build()
    assert summary["status"] == "ok"
    assert summary["round"] == 2
    assert summary["files"] == 2
    assert summary["diff_lines"] == 5
    assert summary["log"] == []
    assert summary["security_path_globs"] == GLOBS
    written = json.loads(open(summary["context_path"]).read())
    assert set(written) == {
        "diff_payload",
        "security_path_globs",
        "iac_detected",
        "iac_prompt_modified",
        "iac_ci_detected",
        "prompt_modified_reviewers",
        "prompt_defense_missing",
        "architecture_docs",
        "architecture_scope_map",
    }
    for key in ("iac_detected", "iac_prompt_modified", "iac_ci_detected"):
        assert isinstance(written[key], bool)
        assert summary[key] is written[key]
    for key in ("prompt_modified_reviewers", "prompt_defense_missing"):
        assert isinstance(written[key], list)
        assert summary[key] == written[key]
    assert summary["architecture_scope_map"] == written["architecture_scope_map"]
    assert summary["architecture_docs_count"] == len(written["architecture_docs"])
    assert context == written
    assert summary["context_path"].endswith("context-round-2.json")


def test_empty_diff(env: Env) -> None:
    env.raw = ""
    summary, context = env.build()
    assert summary == {
        "status": "empty",
        "message": "Nothing to review — diff against 'origin/main' is empty.",
    }
    assert context is None


def test_fm14_abort(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_context, "check_deletion_integrity", _offenders)
    summary, context = env.build()
    assert summary["status"] == "abort"
    assert summary["failure_mode"] == "FM-14"
    assert summary["message"] == (
        "Warning: the following files are shown as deleted in the diff but are "
        "present\nin the index (likely restored by a merge with the base branch):"
        "\n  - a.py\n  - b.py\n"
        "Run `git rm <path>` for each and commit before re-running the review."
    )
    assert context is None


def test_fm3_abort_exact_message(env: Env) -> None:
    env.limits = {"max_changed_files": 1, "max_diff_lines": 3000}
    summary, context = env.build()
    assert summary["failure_mode"] == "FM-3"
    assert summary["message"] == (
        "Diff too large: 2 files / 5 lines (limits: max_changed_files=1, "
        "max_diff_lines=3000). Reduce scope or increase limits in "
        "`.adversarial-review.yaml`."
    )
    assert context is None


def test_fm17_after_failed_recapture(env: Env) -> None:
    env.verify_results = [DIVERGENCE]
    summary, _ = env.build()
    assert summary["failure_mode"] == "FM-17"
    assert summary["message"] == (
        "Diff capture is unreliable: the parsed diff does not match the "
        "working tree for the following file(s):\n"
        "  - a.py: content-mismatch — line 3" + FM17_TAIL
    )
    assert env.verify_calls == 2


def test_recovers_when_recapture_clean(env: Env) -> None:
    env.raws = [_raw("a.py", "b.py"), _raw("a.py", "c.py")]
    env.names = "a.py\nc.py\n"
    env.verify_results = [DIVERGENCE, []]
    summary, _ = env.build()
    assert summary["status"] == "ok"
    assert env.parsed == [_raw("a.py", "b.py"), _raw("a.py", "c.py")]


def test_file_count_mismatch(env: Env) -> None:
    env.names = "a.py\nb.py\nc.py\n"
    summary, _ = env.build()
    assert summary["failure_mode"] == "FM-17"
    assert summary["message"] == (
        "diff captures 2 file(s) but git diff --name-only reports 3"
    )


@pytest.mark.parametrize("sep", ["\x0c", "\u2028"])
def test_header_count_ignores_header_text_after_line_separator(
    env: Env, sep: str
) -> None:
    env.raw = _raw("a.py", "b.py").replace(
        "diff --git a/b.py", f"+x{sep}diff --git a/z.py b/z.py\ndiff --git a/b.py"
    )
    summary, _ = env.build()
    assert summary["status"] == "ok"


def test_typechange_duplicate_header_counts_once(env: Env) -> None:
    env.raw = _raw("a.py", "a.py", "b.py")
    summary, _ = env.build()
    assert summary["status"] == "ok"


def test_binary_rename_mode_only_no_false_fm17(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import normalize_diff
    import verify_diff_capture

    env.raw = (
        "diff --git a/img.png b/img.png\nnew file mode 100644\n"
        "Binary files /dev/null and b/img.png differ\n"
        "diff --git a/old.py b/new.py\nsimilarity index 100%\n"
        "rename from old.py\nrename to new.py\n"
        "diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n"
        "diff --git a/dé.txt b/dé.txt\nold mode 100644\nnew mode 100755\n"
    )
    env.names = "img.png\nnew.py\nrun.sh\ndé.txt\n"
    monkeypatch.setattr(build_context, "parse_diff", normalize_diff.parse_diff)
    monkeypatch.setattr(
        build_context, "verify_diff_capture", verify_diff_capture.verify_diff_capture
    )
    summary, _ = env.build()
    assert summary["status"] == "ok"


def test_empty_recapture_aborts(env: Env) -> None:
    env.names = "a.py\n"
    env.raws = [_raw("a.py"), ""]
    env.verify_results = [DIVERGENCE]
    summary, _ = env.build()
    assert summary["failure_mode"] == "FM-17"
    assert summary["message"] == (
        "diff captures 0 file(s) but git diff --name-only reports 1"
    )


def test_limits_are_strict(env: Env) -> None:
    for max_files, max_lines, ok in [(2, 5, True), (1, 5, False), (2, 4, False)]:
        env.limits = {"max_changed_files": max_files, "max_diff_lines": max_lines}
        summary, _ = env.build()
        assert (summary["status"] == "ok") is ok
        if not ok:
            assert summary["failure_mode"] == "FM-3"


def test_blank_name_only_lines_ignored(env: Env) -> None:
    env.names = "\n\na.py\n\nb.py\n\n\n"
    summary, _ = env.build()
    assert summary["status"] == "ok"


@pytest.mark.parametrize(
    "run_text",
    [
        json.dumps({"base_ref": "--output=x", "current_round": 1}),
        json.dumps({"base_ref": "", "current_round": 1}),
        json.dumps({"current_round": 1}),
        json.dumps({"base_ref": BASE, "current_round": "1"}),
        json.dumps({"base_ref": BASE, "current_round": True}),
        json.dumps({"base_ref": BASE, "current_round": 0}),
        "{not json",
    ],
)
def test_invalid_run_json_rejected(env: Env, tmp_path: Path, run_text: str) -> None:
    (tmp_path / ".adversarial-review" / "run.json").write_text(run_text)
    with pytest.raises(ValueError, match="run.json"):
        env.build()
    assert env.git_calls == []


def test_main_error_line(
    env: Env,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(args: list[str]) -> str:
        raise RuntimeError("boom")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(build_context, "_git", boom)
    assert build_context.main(["--repo-root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert out == '{"status": "error", "message": "boom"}\n'


def test_main_prints_one_json_line(
    env: Env,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env.raw = ""
    monkeypatch.chdir(tmp_path)
    assert build_context.main(["--repo-root", str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["status"] == "empty"


def test_main_resolves_repo_toplevel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # nosec
    (tmp_path / "sub").mkdir()
    seen: list[tuple[str, str]] = []

    def fake_build(root: str, run_dir: str) -> tuple[dict[str, Any], None]:
        seen.append((root, os.getcwd()))
        return {"status": "empty"}, None

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(build_context, "build", fake_build)
    assert build_context.main(["--repo-root", "sub"]) == 0
    top = str(tmp_path.resolve())
    assert seen == [(top, top)]


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as exc:
        build_context.main(["--help"])
    assert exc.value.code == 0


def test_git_decodes_non_utf8_output(monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        returncode = 0
        stdout = "ok"
        stderr = ""

    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> Done:
        seen.update(kwargs)
        return Done()

    monkeypatch.setattr(build_context.subprocess, "run", fake_run)
    assert vars(build_context)["_git"](["diff"]) == "ok"
    assert seen["encoding"] == "utf-8"
    assert seen["errors"] == "replace"


def _const(value: bool) -> Callable[[Any], bool]:
    return lambda _p: value


def _names(names: list[str]) -> Callable[[Any, Any], list[str]]:
    return lambda _p, _m: names


def _prompt(env: Env, name: str, text: str | bytes) -> None:
    path = Path(env.root) / AGENT_PROMPT_PATHS[name]
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text)


def test_detector_results_wired(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_context, "detect_iac", _const(True))
    monkeypatch.setattr(build_context, "detect_iac_prompt_modified", _const(False))
    monkeypatch.setattr(build_context, "detect_iac_ci", _const(True))
    monkeypatch.setattr(build_context, "detect_prompt_modified", _names(["security"]))
    _prompt(env, "security", "\n".join(DEFENSE_ANCHOR_PHRASES["security"]))
    summary, context = env.build()
    assert context is not None
    for out in (summary, context):
        assert out["iac_detected"] is True
        assert out["iac_prompt_modified"] is False
        assert out["iac_ci_detected"] is True
        assert out["prompt_modified_reviewers"] == ["security"]
        assert out["prompt_defense_missing"] == []


def test_no_architecture_docs_keys_present(env: Env) -> None:
    _, context = env.build()
    assert context is not None
    assert context["architecture_docs"] == []
    assert context["architecture_scope_map"] == []


def test_prompt_modified_excludes_meta_critic(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        build_context,
        "detect_prompt_modified",
        _names(["meta_critic", "security"]),
    )
    _prompt(env, "security", "")
    _prompt(env, "meta_critic", "")
    summary, _ = env.build()
    assert summary["prompt_modified_reviewers"] == ["security"]
    assert "meta_critic" in summary["prompt_defense_missing"]


@pytest.mark.parametrize("content", [None, b"\xff\xfe"])
def test_unreadable_prompt_fails_closed(
    env: Env, monkeypatch: pytest.MonkeyPatch, content: bytes | None
) -> None:
    monkeypatch.setattr(build_context, "detect_prompt_modified", _names(["generalist"]))
    if content is not None:
        _prompt(env, "generalist", content)
    summary, _ = env.build()
    assert summary["status"] == "ok"
    assert "generalist" in summary["prompt_defense_missing"]


_REJECT = "[context-builder] Step 7: rejected generic glob token(s): **/*.py"


def _arch_doc(env: Env, globs: list[str]) -> None:
    doc = Path(env.root) / "docs/architecture/a.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("`**/*.py`")
    env.architecture = {"docs": ["docs/architecture/**"], "path_globs": globs}


def test_rejected_glob_log_line(env: Env) -> None:
    _arch_doc(env, [])
    summary, _ = env.build()
    assert summary["log"] == [
        _REJECT + " — scope map empty, architecture will be skipped; set "
        "architecture.path_globs to restore coverage"
    ]


def test_rejected_glob_log_line_no_suffix_when_map_nonempty(env: Env) -> None:
    _arch_doc(env, ["src/app/**"])
    summary, _ = env.build()
    assert summary["log"] == [_REJECT]
    assert summary["architecture_scope_map"] == ["src/app/**"]


def test_diff_uses_merge_base(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    gate: list[str] = []

    def record(base: str) -> list[str]:
        gate.append(base)
        return []

    monkeypatch.setattr(build_context, "check_deletion_integrity", record)
    env.build()
    diffs = [c for c in env.git_calls if c[0] == "diff"]
    assert diffs
    assert all(c[-1] == "deadbeef" for c in diffs)
    assert gate == ["deadbeef"]
    assert set(env.parse_bases) == {"deadbeef"}


def _run(cwd: Path, *args: str) -> str:
    return subprocess.run(  # nosec B603 B607
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def real_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _run(tmp_path, "init", "-b", "main")
    for k, v in (
        ("user.name", "t"),
        ("user.email", "t@example.com"),
        ("commit.gpgsign", "false"),
    ):
        _run(tmp_path, "config", k, v)

    def commit(name: str) -> None:
        (tmp_path / name).write_text("x = 1\n")
        _run(tmp_path, "add", name)
        _run(tmp_path, "commit", "-m", name)

    commit("shared.py")
    _run(tmp_path, "checkout", "-b", "feature")
    commit("pr.py")
    _run(tmp_path, "checkout", "main")
    commit("base_only.py")
    _run(tmp_path, "checkout", "feature")
    run = tmp_path / ".adversarial-review"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"base_ref": "main", "current_round": 1}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(vars(build_context), "_enrich", _no_enrichments)
    return tmp_path


def _real_build(root: Path) -> tuple[dict[str, Any], dict[str, Any] | None]:
    return build_context.build(str(root), str(root / ".adversarial-review"))


def _paths(context: dict[str, Any] | None) -> set[str]:
    assert context is not None
    return {f["path"] for f in context["diff_payload"]["files"]}


def test_payload_excludes_files_added_on_base_after_branch_point(
    real_repo: Path,
) -> None:
    _, context = _real_build(real_repo)
    assert _paths(context) == {"pr.py"}
    assert context is not None
    assert (
        context["diff_payload"]["base_ref"]
        == _run(real_repo, "merge-base", "main", "HEAD").strip()
    )


def test_payload_keeps_uncommitted_changes(real_repo: Path) -> None:
    (real_repo / "shared.py").write_text("x = 2\n")
    _, context = _real_build(real_repo)
    assert _paths(context) == {"pr.py", "shared.py"}


def _advance_main(root: Path, count: int) -> None:
    _run(root, "checkout", "main")
    for i in range(count):
        (root / f"moved_{i}.py").write_text("y = 1\n")
    _run(root, "add", *[f"moved_{i}.py" for i in range(count)])
    _run(root, "commit", "-m", "advance main")
    _run(root, "checkout", "feature")


def test_payload_unchanged_when_base_advances_between_rounds(real_repo: Path) -> None:
    _, first = _real_build(real_repo)
    _advance_main(real_repo, 3)
    run_json = real_repo / ".adversarial-review" / "run.json"
    run_json.write_text(json.dumps({"base_ref": "main", "current_round": 2}))
    _, second = _real_build(real_repo)
    assert first is not None and second is not None
    assert second["diff_payload"]["files"] == first["diff_payload"]["files"]
    assert second["diff_payload"]["base_ref"] == first["diff_payload"]["base_ref"]


def test_fm3_ignores_files_added_on_base_after_round_one(real_repo: Path) -> None:
    _real_build(real_repo)
    _advance_main(real_repo, 101)
    run_json = real_repo / ".adversarial-review" / "run.json"
    run_json.write_text(json.dumps({"base_ref": "main", "current_round": 2}))
    summary, context = _real_build(real_repo)
    assert summary["status"] == "ok"
    assert _paths(context) == {"pr.py"}


def test_deletion_gate_ignores_files_added_on_base(real_repo: Path) -> None:
    _run(real_repo, "checkout", "main", "--", "base_only.py")
    (real_repo / "base_only.py").unlink()
    summary, _ = _real_build(real_repo)
    assert summary["status"] == "ok"


def test_missing_merge_base_names_base_ref(real_repo: Path) -> None:
    (real_repo / ".adversarial-review" / "run.json").write_text(
        json.dumps({"base_ref": "no-such-ref", "current_round": 1})
    )
    with pytest.raises(RuntimeError) as exc:
        _real_build(real_repo)
    msg = str(exc.value)
    assert "no-such-ref" in msg
    assert "merge-base" in msg
    assert "--unshallow" in msg
