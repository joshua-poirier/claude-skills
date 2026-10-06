import logging
import re
import shutil
import subprocess  # nosec B404
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

logger = logging.getLogger(__name__)

# Ruff prints "Would reformat: <path>" (one per file) in `format --check` mode.
_WOULD_REFORMAT_RE = re.compile(r"^Would reformat:\s*(.+)$")


def _within_root(path: Path, root_resolved: Path) -> bool:
    """Return True iff path resolves to a location inside root_resolved."""
    try:
        path.resolve().relative_to(root_resolved)
        return True
    except ValueError:
        return False


def _ci_configures_ruff_format(repo_root: Path) -> bool:
    """True if any GitHub Actions workflow file references `ruff format`."""
    workflows_dir = repo_root / ".github" / "workflows"
    if not workflows_dir.is_dir():
        return False
    for pattern in ("*.yml", "*.yaml"):
        for wf in sorted(workflows_dir.glob(pattern)):
            try:
                text = wf.read_text(encoding="utf-8")
            except OSError:
                continue
            if "ruff format" in text:
                return True
    return False


def _makefile_configures_ruff_format(repo_root: Path) -> bool:
    """True if the Makefile invokes `ruff format` (the space discriminates the
    command from a hyphenated target name such as `lint-ruff-format:`)."""
    makefile = repo_root / "Makefile"
    if not makefile.is_file():
        return False
    try:
        text = makefile.read_text(encoding="utf-8")
    except OSError:
        return False
    return "ruff format" in text


def _pyproject_configures_ruff_format(repo_root: Path) -> bool:
    """True if pyproject.toml declares a [tool.ruff.format] table."""
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        return False
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return False
    return "[tool.ruff.format]" in text


def detect_ruff_format_gate(repo_root: Path) -> bool:
    """Return True if ruff formatting is configured as a CI gate.

    Heuristic, in order of preference (any single match enables):
    1. A GitHub Actions workflow references `ruff format`.
    2. The Makefile invokes `ruff format`.
    3. pyproject.toml declares a [tool.ruff.format] table.
    """
    return (
        _ci_configures_ruff_format(repo_root)
        or _makefile_configures_ruff_format(repo_root)
        or _pyproject_configures_ruff_format(repo_root)
    )


def _changed_python_anchors(diff_payload: "DiffPayload") -> dict[str, int]:
    """Map each new-side .py path to its first changed hunk's start_line.

    De-duplicated and order-independent (dict keyed by path). The anchor line is
    used so the emitted finding lands on a real diff line, satisfying the
    generalist reviewer's "lines must exist in the diff hunk" rule.
    """
    anchors: dict[str, int] = {}
    for entry in diff_payload.get("files", []):
        path: str = entry.get("path") or ""
        if not path.endswith(".py") or entry.get("side") != "new":
            continue
        if path in anchors:
            continue
        hunks = entry.get("hunks", [])
        # Fall back to line 1 when no hunk data is available (e.g. a newly added
        # file with no diff hunks, or a stale diff_payload entry). Line 1 is safe:
        # it always exists and ensures the gap lands on a real file line.
        first_start = hunks[0].get("start_line", 1) if hunks else 1
        anchors[path] = first_start
    return anchors


def _venv_is_git_tracked(repo_root: Path) -> bool:
    """True iff git tracks anything at or under `.venv`. A venv is never committed
    legitimately, so a tracked one (including a tracked `.venv` symlink, which makes
    `git ls-files <.venv/bin/ruff>` fail with "beyond a symbolic link") came from the
    branch under review and its ruff must not be executed. Fails open (False) outside
    a git repo, if git is unavailable, or if git times out."""
    try:
        out = subprocess.run(  # nosec B603 B607
            ["git", "ls-files", "--", ".venv"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(out.strip())


def _ruff_argv(repo_root: Path) -> list[str]:
    """Argv prefix to invoke ruff: PATH, then the repo's .venv, then `uv run`.

    If git tracks anything under .venv, both the .venv rung and the `uv run` rung
    are skipped (uv would execute that venv's ruff): it is branch-controlled code,
    not the operator's own install. Falls back to bare ``ruff`` when nothing
    resolves; `_invoke_ruff` then hits OSError, logs a warning and returns None.
    """
    on_path = shutil.which("ruff")
    if on_path:
        return [on_path]
    if _venv_is_git_tracked(repo_root):
        return ["ruff"]
    for rel in (".venv/bin/ruff", ".venv/Scripts/ruff.exe"):
        venv_ruff = repo_root / rel
        if venv_ruff.is_file():
            return [str(venv_ruff)]
    if shutil.which("uv"):
        # Best-effort: --frozen/--no-sync never install or lock packages (uv may
        # still create an empty .venv); this only finds a ruff already present in
        # the project environment.
        return ["uv", "run", "--frozen", "--no-sync", "ruff"]
    return ["ruff"]


def _invoke_ruff(args: list[str], repo_root: Path):
    """Run a ruff command in repo_root. Returns the CompletedProcess, or None if
    the binary is unavailable or the call times out (caller treats None as
    'cannot determine')."""
    try:
        return subprocess.run(  # nosec B603 B607
            args,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("ruff format check skipped: %s failed: %r", args[0], exc)
        return None


def _run_ruff_format_check(files: list[str], repo_root: Path) -> list[str] | None:
    """Return the list of paths ruff would reformat.

    Returns []   when every file is already formatted (exit 0).
    Returns None when ruff could not be run or its result is unattributable:
                 - No ruff resolvable (not on PATH, no .venv ruff, no uv) or
                   TimeoutExpired.
                 - Exit 1 with no parseable 'Would reformat' lines (e.g. ruff
                   printed an unexpected message format — conservative: do not
                   invent findings).
                 - Exit 2 (ruff internal error, broken config, unknown flag):
                   falls into the nonzero branch, no 'Would reformat' lines are
                   present, so None is returned. This is the intended conservative
                   behaviour — a config error must not produce spurious findings.
                 - A changed file does not exist on disk at review time (stale/
                   phantom path): ruff errors on the missing path and exits
                   non-zero with no 'Would reformat' lines, so the entire batch
                   returns None. To prevent one phantom path from suppressing
                   real failures in the rest of the batch, the sole caller
                   (check_ruff_format) pre-filters `files` to those that exist
                   on disk before invoking, so phantom paths are dropped before
                   they reach ruff.
                 The caller (check_ruff_format) treats None the same as []: emit
                 no gap dicts for this batch.
    """
    base = ["format", "--check", "--force-exclude", "--", *files]
    result = _invoke_ruff([*_ruff_argv(repo_root), *base], repo_root)
    if result is None:
        return None
    if result.returncode == 0:
        return []
    reformatted: list[str] = []
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    for line in combined.splitlines():
        m = _WOULD_REFORMAT_RE.match(line.strip())
        if m:
            reformatted.append(m.group(1).strip())
    if not reformatted:
        # Nonzero exit but nothing attributable (e.g. ruff config error, or uv
        # unable to spawn ruff). Be conservative: do not invent findings.
        logger.warning(
            "ruff format check inconclusive: exit %s: %s",
            result.returncode,
            (result.stderr or "").strip()[:200],
        )
        return None
    return reformatted


def _run_ruff_format_fix(files: list[str], repo_root: Path) -> bool:
    """Run `ruff format` (no `--check`) on files, rewriting them in place.

    Returns True iff the command completed with exit code 0 — ruff format's
    normal outcome whether or not it actually changed any file. Returns False
    when the binary is unavailable, times out, or exits non-zero (e.g. one
    file in the batch has a syntax error ruff cannot format).

    The caller (`check_ruff_format`) does NOT branch on this return value:
    `ruff format` on a batch can partially succeed (rewrite several files)
    even while the invocation as a whole exits non-zero, so the caller always
    re-runs `_run_ruff_format_check` afterward and rebuilds its result from
    that, rather than trusting this function's own exit code as a proxy for
    which files were actually fixed.
    """
    base = ["format", "--force-exclude", "--", *files]
    result = _invoke_ruff([*_ruff_argv(repo_root), *base], repo_root)
    return result is not None and result.returncode == 0


def _match_flagged(
    anchors: dict[str, int], reformatted: list[str], repo_root: Path
) -> list[str]:
    """Intersect ruff's reported paths with the input paths, comparing resolved
    absolute paths so it works whether ruff echoes relative or absolute paths.

    Ruff's output format for 'Would reformat: <path>' uses paths relative to the
    cwd passed to subprocess (repo_root here), but ruff may emit absolute paths
    in some invocation modes (e.g. when called from a subdirectory or when the
    input path itself is absolute). Resolving both sides via .resolve() handles
    both cases uniformly without parsing ruff's output format version-by-version.
    """
    root_resolved = repo_root.resolve()
    flagged_abs = {
        (repo_root / p).resolve()
        for p in reformatted
        if _within_root(repo_root / p, root_resolved)
    }
    matched: list[str] = []
    for path in anchors:
        if (repo_root / path).resolve() in flagged_abs:
            matched.append(path)
    return matched


def check_ruff_format(
    diff_payload: "DiffPayload", repo_root: str, autofix: bool = False
) -> list[dict]:
    """Detect a ruff-format CI gate and, if present, report changed Python files
    that fail `ruff format --check`.

    ``repo_root`` must be an explicit absolute or CWD-relative path to the
    repository root (e.g. from ``git rev-parse --show-toplevel``). There is no
    default: the containment boundary computed by ``_within_root`` depends on
    resolving ``repo_root``, and a caller launched from a subdirectory would
    silently narrow the boundary to that subdirectory rather than the repo root,
    causing legitimate files in sibling directories to be dropped. Forcing
    callers to be explicit prevents this correctness trap.

    ``autofix``, when True, runs `ruff format` (no `--check`) on the flagged
    files after detection, rewriting them in place, then re-verifies with
    `--check`. A file that comes back clean is dropped from the returned list
    entirely — the finding never exists to report, so it never reaches the
    reviewer/meta-critic/ledger pipeline. A file ruff cannot fix (fix
    invocation fails, the post-fix re-check is inconclusive, or the file is
    still flagged after the fix attempt) falls back to being reported exactly
    as in the default (autofix=False) path. Fixed files are left as on-disk
    working-tree changes; this function does not stage or commit them. Every
    file dropped by autofix is logged at INFO level (see the implementation
    below) — this log line is the only record that the working tree was
    mutated.

    Returns a list of gap dicts (one per still-failing file) mirroring the shape
    the generalist reviewer consumes for ``dependency_gaps``. Returns [] when no
    gate is detected, no Python files changed, every file is formatted (or was
    successfully autofixed), or ruff could not be run — this is enrichment,
    never a hard gate.

    **Enrichment-only exception contract:** this function does not swallow
    exceptions internally — any exception propagates to the caller. Callers
    must wrap the call in ``try/except`` and treat an exception identically to
    a ``[]`` return (i.e., omit ``ruff_format_failures`` from the payload).
    See ``context-builder/SKILL.md`` Step 9f for the canonical caller pattern.
    """
    root = Path(repo_root)
    if not detect_ruff_format_gate(root):
        return []
    anchors = _changed_python_anchors(diff_payload)
    root_resolved = root.resolve()
    # Pre-filter to paths that (a) resolve inside the repo root and (b) exist on
    # disk at review time. The existence check isolates a single phantom/stale
    # path to itself instead of letting it collapse the entire ruff batch to None
    # (see _run_ruff_format_check). A path that fails either check simply yields
    # no finding for that file.
    anchors = {
        p: line
        for p, line in anchors.items()
        if _within_root(root / p, root_resolved) and (root / p).is_file()
    }
    if not anchors:
        return []
    reformatted = _run_ruff_format_check(list(anchors.keys()), root)
    if not reformatted:  # [] (all formatted) or None (could not run)
        return []
    matched = _match_flagged(anchors, reformatted, root)
    if not matched:
        return []
    if autofix:
        # Ignore _run_ruff_format_fix's own return value: `ruff format` on a
        # batch can partially succeed (rewrite several files) even while it
        # exits non-zero overall, so always re-check afterward and rebuild
        # `matched` from that result rather than gating on the fix's exit code.
        _run_ruff_format_fix(matched, root)
        still_bad = _run_ruff_format_check(matched, root)
        if still_bad is None:
            # Inconclusive re-check (e.g. nonzero exit with no parseable
            # 'Would reformat' lines) must NOT be treated as "clean" — fall
            # back to reporting the original matched set unchanged.
            still_bad = matched
        new_matched = _match_flagged(anchors, still_bad, root)
        fixed = sorted(set(matched) - set(new_matched))
        if fixed:
            logger.info(
                "ruff format autofixed %d file(s): %s", len(fixed), ", ".join(fixed)
            )
        matched = new_matched
        if not matched:
            return []
    gaps: list[dict] = []
    for path in matched:
        anchor_line = anchors[path]
        gaps.append(
            {
                "file": path,
                "side": "new",
                "start_line": anchor_line,
                "end_line": anchor_line,
                "severity": "medium",
                "title": f"File not formatted per `ruff format --check`: {path}",
                "explanation": (
                    f"'{path}' fails `ruff format --check`. This repository gates merges "  # noqa: E501
                    f"on ruff formatting (detected via a CI workflow, the Makefile, or a "  # noqa: E501
                    f"[tool.ruff.format] table in pyproject.toml), so this file would block "  # noqa: E501
                    f"CI until reformatted. `ruff format --check` is independent of "
                    f"`ruff check`: a file can pass lint rules and still fail formatting "  # noqa: E501
                    f"(dict-literal layout, blank-line placement, quote style, etc.)."
                ),
                "suggestion": (
                    f"Run `ruff format {path}` (or the repo's format target, e.g. "
                    f"`make format`) to reformat the file, then commit the result."
                ),
            }
        )
    return gaps
