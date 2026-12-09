"""Re-run Phase 6 acceptance probes. Reads {"met": [criterion, ...], "probes":
[closed-class probe, ...]} on stdin and prints one JSON line {"results":
[{criterion, class, verdict, detail}], "statuses": [...], "met": N,
"verified_met": M}; verdict is pass | fail | invalid and statuses[i] is the
final status of met[i]. Never raises: every probe is wrapped, and main()
mirrors run_state.main's never-crash backstop. Probe text is untrusted model
output, so no shell is ever used. Run it from the repository root."""

import json
import os
import pathlib
import re
import signal
import subprocess  # nosec B404
import sys
import time
from contextlib import suppress
from typing import Any

# pytest escapes non-ASCII params with backslashes; only the [...] part may have one.
_TEST_ID = re.compile(r"[A-Za-z0-9_./:\]-]+(?:\[[A-Za-z0-9_./:\[\]\\-]*)?")
# Exact argv only: no path-qualified binaries, fetchers/installers, or free subcommands.
_RUNNERS = {
    ("pytest",),
    ("python3", "-m", "pytest"),
    ("python", "-m", "pytest"),
    ("uv", "run", "--frozen", "pytest"),  # --frozen: never rewrite uv.lock
}
_TIMEOUT_S = 60  # per test-passes probe
_PATTERN_TIMEOUT_S = 10  # per regex search
_BUDGET_S = 90  # whole run, so the controller's 2-minute Bash default is never hit
_TEST_FILE = re.compile(r"(?:.*/)?(?:test_[^/]*|[^/]*_test)\.py")
# pytest exits 0 when the selected tests were only skipped/xfailed, so a pass also
# needs a final summary line reporting passes and nothing that did not really pass.
_PASSED = re.compile(r"\b\d+ passed\b")
_NOT_PASSED = re.compile(r"\b(?:failed|skipped|xfailed|xpassed|deselected|errors?)\b")
# Regex worker exit codes: 0 found, 3 not found, 4 file over 1 MB (not scanned in
# full, so "not found" would be a false negative); anything else is an error.
_GREP = (
    "import re,sys;"
    "t=open(sys.argv[2],encoding='utf-8',errors='replace').read(1_000_001);"
    "len(t)>1_000_000 and sys.exit(4);"
    "sys.exit(0 if re.search(sys.argv[1],t,re.M) else 3)"
)


def _resolve(root: pathlib.Path, rel: Any) -> pathlib.Path:
    if not isinstance(rel, str) or not rel:
        raise ValueError("path missing")
    candidate = root / rel
    real = candidate.resolve()
    if not real.is_relative_to(root):
        raise ValueError("path outside repo")
    if real != pathlib.Path(os.path.normpath(candidate)):
        raise ValueError("path contains a symlink")
    return real


def _spawn(
    argv: list[str], root: pathlib.Path, cap: float, deadline: float
) -> tuple[int, str] | str:
    """(exit code, stdout), or a fail detail when the budget or the timeout ran out.
    The child gets its own process group so a timeout also kills grandchildren."""
    limit = min(cap, deadline - time.monotonic())
    if limit <= 0:
        return "verification budget exhausted"
    try:
        proc = subprocess.Popen(  # nosec B603
            argv,
            cwd=root,
            shell=False,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
    except OSError as exc:
        return f"runner could not start: {exc.strerror}"
    try:
        out, _ = proc.communicate(timeout=limit)
        return proc.returncode, out
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return f"timed out after {limit:.0f}s"


def _run_test(
    root: pathlib.Path, probe: dict[str, Any], deadline: float
) -> tuple[str, str]:
    test, runner = probe.get("test"), probe.get("runner")
    if (
        not isinstance(test, str)
        or not _TEST_ID.fullmatch(test)
        or test[0] in "-/"
        or ".." in test.split("::")[0].split("/")
        or "\\" in test.split("::")[0]
    ):
        raise ValueError("bad test id")
    if not isinstance(runner, list) or tuple(map(str, runner)) not in _RUNNERS:
        raise ValueError("runner missing or not allowed")
    file_part = test.split("::")[0]
    if not _TEST_FILE.fullmatch(file_part):
        raise ValueError("test id must name a test_*.py or *_test.py file")
    if not _resolve(root, file_part).is_file():  # rejects symlinks and outside paths
        return "fail", "test file not found"
    res = _spawn([*runner, test], root, _TIMEOUT_S, deadline)
    if isinstance(res, str):
        return "fail", res
    code, out = res
    lines = out.strip().splitlines()
    summary = lines[-1].strip(" =") if lines else ""
    if code != 0:
        return "fail", f"exit {code}"
    if not _PASSED.search(summary) or _NOT_PASSED.search(summary):
        return "fail", f"not a clean pass: {summary or 'no summary'}"
    return "pass", summary


def _check(
    root: pathlib.Path, probe: dict[str, Any], deadline: float
) -> tuple[str, str]:
    cls = probe.get("class")
    if cls == "test-passes":
        return _run_test(root, probe, deadline)
    if cls not in ("pattern-present", "pattern-absent", "file-exists"):
        raise ValueError(f"unknown class {cls!r}")
    path = _resolve(root, probe.get("path"))
    if not path.is_file():
        return "fail", "file not found"
    if cls == "file-exists":
        return "pass", "file exists"
    pattern = probe.get("pattern")
    if not isinstance(pattern, str) or not pattern:
        raise ValueError("pattern missing")
    re.compile(
        pattern, re.MULTILINE
    )  # re.error is caught by verify(); compiling never backtracks
    # Killable worker: stdlib re has no timeout, so a bad pattern would hang us.
    res = _spawn(
        [sys.executable, "-I", "-c", _GREP, pattern, str(path)],
        root,
        _PATTERN_TIMEOUT_S,
        deadline,
    )
    if isinstance(res, str):
        return "fail", res
    code = res[0]
    if code == 4:
        return "fail", "file larger than 1 MB; pattern check not run"
    if code not in (0, 3):
        return "fail", "pattern check errored"
    found = code == 0
    return ("pass" if found == (cls == "pattern-present") else "fail"), (
        "pattern found" if found else "pattern not found"
    )


def verify(
    probes: list[Any], repo_root: str = ".", budget_s: float = _BUDGET_S
) -> list[dict[str, Any]]:
    root = pathlib.Path(repo_root).resolve()
    deadline = time.monotonic() + budget_s
    results: list[dict[str, Any]] = []
    for raw in probes:
        probe: dict[str, Any] = raw if isinstance(raw, dict) else {}  # type: ignore[reportUnknownVariableType]
        try:
            verdict, detail = _check(root, probe, deadline)
        except Exception as exc:  # noqa: BLE001 — one bad probe must not sink the rest
            verdict, detail = "invalid", str(exc)
        results.append(
            {
                "criterion": probe.get("criterion", ""),
                "class": probe.get("class", ""),
                "verdict": verdict,
                "detail": detail,
            }
        )
    return results


def aggregate(met: list[Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    """Final status of each Met criterion, in order. A row stays Met only with at least
    one probe and every probe passing. Probes are matched on exact criterion text:
    duplicate criteria share their probes, and probes matching no Met criterion are
    ignored."""
    statuses: list[str] = []
    for criterion in met:
        mine = [r for r in results if r["criterion"] == criterion]
        bad = next((r for r in mine if r["verdict"] != "pass"), None)
        if not mine:
            statuses.append("Partial (unverified: no probe)")
        elif bad:
            why = " ".join(f"{bad['verdict']}: {bad['detail']}".split()).replace(
                "|", "/"
            )  # keep the table intact
            statuses.append(f"Partial (unverified: {why})")
        else:
            statuses.append("Met")
    return {
        "statuses": statuses,
        "met": len(met),
        "verified_met": statuses.count("Met"),
    }


def main() -> int:
    try:
        data = json.load(sys.stdin)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("met"), list)
            or not isinstance(data.get("probes"), list)
        ):
            raise ValueError('stdin must be {"met": [...], "probes": [...]}')
        results = verify(data["probes"])
        print(json.dumps({"results": results, **aggregate(data["met"], results)}))
        return 0
    except Exception as exc:  # noqa: BLE001 — never-crash backstop
        print(json.dumps({"results": [], "error": f"{type(exc).__name__}: {exc}"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
