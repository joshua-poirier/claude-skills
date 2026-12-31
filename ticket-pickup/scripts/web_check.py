"""Deterministic web-check steps for /ticket-pickup Phase 6: the skip gates,
the overall token derived from the skill's result table, and the PR-body
update. The table is read from a file so untrusted text never reaches a shell."""

import argparse
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

from ticket_read import _default_run_shell  # pyright: ignore[reportPrivateUsage]

# ponytail: these substra paths are hard-coded because the ticket names them; move them into the project skill (e.g. a paths file it owns) if a second repo adopts web-check.  # noqa: E501
UI_PREFIXES = ("frontend/apps/web/src/", "frontend/packages/ui/")
_TEST_FILE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$|/__(?:tests|snapshots)__/")
# Tolerates the markdown the prompt itself uses: `SKIP: x`, **SKIP:** x, skip: x.
_SKIP = re.compile(r"[`*_ \t]*skip[`*_ \t]*:[`*_ \t]*([^\n]*?)[`*_ \t]*", re.IGNORECASE)

BODY_FILE = ".context/pr-body.md"
_HEADING = "## Web check"
_RESULTS = {"PASS", "FAIL", "UNSURE", "NOT RUN"}
_LABEL_WARNING = "label lookup failed; checking anyway."
_FAILED_WARNING = "web check failed; continuing."
_TICKET_NAMES_CHECK = re.compile(
    r"(?<![\w./-])/web-check\b|headless[ -]browser check", re.IGNORECASE
)
_NEGATED = re.compile(
    r"\b(?:no|not|never|without|don't|skip|skipping)\s+(?:(?:run|running|use|using|need|needed|the|a)\s+)*$",
    re.IGNORECASE,
)


def _ticket_names_check() -> bool:
    try:
        text = Path(".context/ticket.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return any(
        not _NEGATED.search(text[max(0, m.start() - 30) : m.start()])
        for m in _TICKET_NAMES_CHECK.finditer(text)
    )


def gate(
    ticket: int,
    repo: str,
    base: str,
    skip: bool = False,
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> dict[str, object]:
    def result(run: bool, reason: str | None, warning: str | None) -> dict[str, object]:
        return {"run": run, "reason": reason, "warning": warning}

    if skip:
        return result(False, "--skip-web-check", None)
    warning = None
    labels = ""
    try:
        labels = run_shell(
            [
                "gh",
                "issue",
                "view",
                str(ticket),
                "--repo",
                repo,
                "--json",
                "labels",
                "-q",
                ".labels[].name",
            ]
        )
    except RuntimeError:
        warning = _LABEL_WARNING
    if "needs-desktop-check" in labels.splitlines():
        return result(False, "ticket has needs-desktop-check", warning)
    if not os.path.isfile(".claude/skills/web-check/SKILL.md"):
        return result(False, "no web-check skill in this repo", warning)
    if base.startswith("-"):
        raise ValueError(f"base must not start with '-': {base!r}")
    if _ticket_names_check():
        return result(True, "ticket names web check", warning)
    try:
        files = run_shell(
            ["git", "-c", "core.quotePath=false", "diff", "--name-only", "-z"]
            + [f"{base}...HEAD", "--"]
        )
    except RuntimeError:
        return result(False, None, " ".join(filter(None, [warning, _FAILED_WARNING])))
    if not any(
        f.startswith(UI_PREFIXES) and not _TEST_FILE.search(f)
        for f in files.split("\0")
    ):
        return result(False, "no UI files in the diff", warning)
    return result(True, None, warning)


def _sanitise(row: str) -> str:
    row = re.sub(r"</?[A-Za-z][^>]*>", "", row)
    # Innermost links first, repeated, so nested markup cannot reassemble a link.
    prev = None
    while prev != row:
        prev = row
        row = re.sub(r"!?\[([^\[\]]*)\]\([^)]*\)", r"\1", row)
        row = re.sub(r"\[([^\[\]]*)\]\[[^\]]*\]", r"\1", row)
    row = re.sub(r"\]\([^)]*\)|\]\[[^\]]*\]", "]", row)
    row = re.sub(r"(?:https?:)?//[^\s|]+|www\.[^\s|]+", "", row, flags=re.I)
    return row.replace("<", "&lt;").replace(">", "&gt;")


def _neutralise(row: str) -> str:
    # A zero-width space after the trigger stops GitHub linking mentions and
    # #N / owner/repo#N / GH-N refs, which also disarms closing keywords.
    row = re.sub(r"(@|#|\bGH-)(?=\w)", "\\1\u200b", row, flags=re.I)
    # GitHub decodes entities such as &commat; before linking, so escape & too,
    # except the &lt;/&gt; that _sanitise just made.
    return re.sub(r"&(?!(?:lt|gt);)", "&amp;", row)


def _cells(row: str) -> list[str]:
    cells = [c.strip() for c in re.split(r"(?<!\\)\|", row.strip())]
    if cells and cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return cells


def _last_result_table(text: str) -> list[str] | None:
    runs: list[list[str]] = []
    run: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            run.append(line.strip())
            continue
        if run:
            runs.append(run)
        run = []
    if run:
        runs.append(run)
    qualifying = [
        r
        for r in runs
        if len(r) >= 2
        and "Result" in _cells(r[0])
        and _cells(r[1])
        and all(re.fullmatch(r":?-+:?", c) for c in _cells(r[1]))
    ]
    return qualifying[-1] if qualifying else None


def _table_section(table: list[str] | None) -> tuple[str, str, list[str]]:
    if table is None:
        return "UNSURE", "", []
    idx = _cells(table[0]).index("Result")
    values: list[str | None] = []
    failed: list[str] = []
    for row in table[2:]:
        cells = _cells(row)
        value = cells[idx] if idx < len(cells) else None
        values.append(value)
        if value == "FAIL":
            failed.append(_sanitise(row))
    if "FAIL" in values:
        token = "FAIL"  # nosec B105
    elif "PASS" in values and all(v in _RESULTS for v in values):
        token = "PASS" if "UNSURE" not in values else "UNSURE"
    else:
        token = "UNSURE"  # nosec B105
    return token, "\n".join(_neutralise(_sanitise(r)) for r in table) + "\n\n", failed


def overall_token(table_text: str) -> tuple[str, list[str]]:
    token, _, failed = _table_section(_last_result_table(table_text))
    return token, failed


def token(table_file: str) -> dict[str, object]:
    tok, failed = overall_token(Path(table_file).read_text())
    return {"token": tok, "failed_rows": failed}


def _section(table_text: str) -> tuple[str, str, list[str]]:
    token, rows, failed = _table_section(_last_result_table(table_text))
    return token, f"{_HEADING}\n\n{rows}Overall: {token}\n", failed


def splice_section(body: str, section: str) -> str:
    kept: list[str] = []
    skipping = False
    fence = ""
    fence_kept = False
    for line in re.split(r"(?<=\n)", body):
        text = line.rstrip("\r\n")
        m = re.match(r" {0,3}(`{3,}|~{3,})(.*)", text)
        if fence:
            if (
                m
                and m[1][0] == fence[0]
                and len(m[1]) >= len(fence)
                and not m[2].strip()
            ):
                fence = ""
        elif m and not (m[1][0] == "`" and "`" in m[2]):
            fence, fence_kept = m[1], not skipping
        elif text == _HEADING:
            skipping = True
        elif re.match(r" {0,3}##?(?:[ \t]|$)", text):
            skipping = False
        if not skipping:
            kept.append(line)
    rest = "".join(kept)
    if not rest:
        return section
    eol = "\r\n" if "\r\n" in rest else "\n"
    # Close the human's unclosed fence, or the next run reads our heading as code.
    if fence and fence_kept:
        rest += ("" if rest.endswith("\n") else eol) + fence + eol
    section = section.replace("\r\n", "\n").replace("\n", eol)
    if rest.endswith(eol * 2):
        gap = ""
    elif rest.endswith(eol):
        gap = eol
    else:
        gap = eol * 2
    return rest + gap + section


def record(
    table_file: str,
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> dict[str, object]:
    text = Path(table_file).read_text()
    if _last_result_table(text) is None and (m := _SKIP.fullmatch(text.strip())):
        reason = _neutralise(_sanitise(m[1]))[:200].strip()
        return {
            "token": "SKIP",  # nosec B105
            "reason": reason or "no reason given",
            "pr_body_updated": False,
            "failed_rows": [],
        }
    token, section, failed = _section(text)
    out: dict[str, object] = {
        "token": token,
        "pr_body_updated": False,
        "failed_rows": failed,
    }
    try:
        body = run_shell(["gh", "pr", "view", "--json", "body", "-q", ".body"])
    except RuntimeError:
        print("web_check: PR body fetch failed; body not updated", file=sys.stderr)
        return out
    if not body.strip():
        print("web_check: PR body is empty; body not updated", file=sys.stderr)
        return out
    path = Path(BODY_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(splice_section(body, section), newline="")
    try:
        run_shell(["gh", "pr", "edit", "--body-file", BODY_FILE])
    except RuntimeError:
        print("web_check: gh pr edit failed; body not updated", file=sys.stderr)
        return out
    out["pr_body_updated"] = True
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="web_check")
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("gate")
    g.add_argument("--ticket", required=True, type=int)
    g.add_argument("--repo", required=True)
    g.add_argument("--base", required=True)
    g.add_argument("--skip", action="store_true")
    r = sub.add_parser("record")
    r.add_argument("--table-file", required=True)
    t = sub.add_parser("token")
    t.add_argument("--table-file", required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "gate":
            out = gate(args.ticket, args.repo, args.base, args.skip, _default_run_shell)
        elif args.command == "token":
            out = token(args.table_file)
        else:
            out = record(args.table_file, _default_run_shell)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors ticket_read.main
        msg = (str(exc).splitlines() or [""])[0][:200]
        print(json.dumps({"error": f"{type(exc).__name__}: {msg}"}))
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
