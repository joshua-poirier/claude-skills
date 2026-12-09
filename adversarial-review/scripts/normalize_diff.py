import hashlib
import re
from typing import Literal, NotRequired, TypedDict


class HunkEntry(TypedDict):
    start_line: int
    end_line: int
    content: list[str]
    added: NotRequired[list[int]]


class FileEntry(TypedDict):
    path: str | None
    side: str
    hunks: list[HunkEntry]
    renamed_from: str | None
    new_file: NotRequired[bool]


class SharedSymbol(TypedDict):
    value: str
    kind: Literal["path_literal", "variable_reference"]
    files: list[str]
    note: str


class DiffPayload(TypedDict):
    base_ref: str
    round: int
    files: list[FileEntry]
    acceptance_criteria: NotRequired[list[str]]
    shared_symbols: NotRequired[list[SharedSymbol]]


_PATH_LITERAL_RE = re.compile(r"""(["'])([^"']*\/[^"']*\.[^"'/]{1,10})\1""")
_CONFIG_ATTR_RE = re.compile(
    r"""\b(?:(?:self|cls)\.)?(?P<attr>(?:settings|config|cfg|conf)\.\w+)\b"""
)


_GIT_ESCAPES = {
    "a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92,
}  # fmt: skip
_GIT_ESCAPE_RE = re.compile(r"\\([0-7]{3}|.)", re.DOTALL)


def _git_path(raw: str, prefix: str) -> str:
    """Decode a ---/+++ header path: drop git's trailing tab, unquote, strip a/ b/."""
    raw = raw.removesuffix("\t")
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        out = bytearray()
        pos = 0
        for m in _GIT_ESCAPE_RE.finditer(raw[1:-1]):
            out += raw[1:-1][pos : m.start()].encode()
            code = m.group(1)
            if len(code) == 3:
                out.append(int(code, 8) & 0xFF)
            elif code in _GIT_ESCAPES:
                out.append(_GIT_ESCAPES[code])
            else:
                out += m.group(0).encode()
            pos = m.end()
        out += raw[1:-1][pos:].encode()
        raw = out.decode("utf-8", errors="replace")
    return raw.removeprefix(prefix)


def parse_acceptance_criteria(issue_body: str) -> list[str]:
    """Extract acceptance criteria checklist items from issue body markdown.

    Looks for UNCHECKED checklist items ('- [ ]') under an '## Acceptance Criteria'
    heading (case-insensitive, matches variations like '## ACCEPTANCE CRITERIA:',
    '## Acceptance Criteria (v1)', etc.), or all top-level '- [ ]' checklist items
    if no heading exists.

    Returns empty list if none found.

    Note: Only unchecked items ('- [ ]') are extracted. Checked items ('- [x]',
    '- [X]') are intentionally excluded as they represent completed criteria.
    Pre-heading checklist items are not collected when an acceptance criteria
    heading is present.
    """
    if not issue_body:
        return []

    lines = issue_body.splitlines()
    criteria: list[str] = []
    in_acceptance_section = False
    found_heading = False
    pre_heading_items: list[str] = []

    for line in lines:
        stripped = line.strip()
        # Check for exactly ## heading (not ### or deeper)
        if stripped.startswith("##") and not stripped.startswith("###"):
            if stripped.lower().startswith("## acceptance criteria"):
                in_acceptance_section = True
                found_heading = True
            else:
                in_acceptance_section = False
            continue

        # Extract checklist items
        if line.strip().startswith("- [ ]"):
            text = line.strip()[5:].strip()
            # If we found the heading, only extract while in section
            if found_heading:
                if in_acceptance_section:
                    criteria.append(text)
            else:
                # If no heading found yet, collect to pre_heading_items
                pre_heading_items.append(text)

    # If no heading was found, use the pre-heading items we collected
    if not found_heading:
        criteria = pre_heading_items

    return criteria


def _diff_lines(diff_text: str) -> list[str]:
    """Split on \\n only: str.splitlines() also breaks on \\f, \\v, U+2028 and more."""
    lines = diff_text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def parse_diff(diff_text: str, base_ref: str, round: int) -> DiffPayload:
    """Parse git diff output into a structured payload for reviewer agents."""
    files: list[FileEntry] = []
    current_file: FileEntry | None = None
    current_hunk: HunkEntry | None = None
    old_path: str | None = None
    new_path: str | None = None

    for line in _diff_lines(diff_text):
        if line.startswith("diff --git "):
            if current_hunk is not None and current_file is not None:
                current_file["hunks"].append(current_hunk)
                current_hunk = None
            if current_file is not None:
                files.append(current_file)
            current_file = None
            old_path = None
            new_path = None

        elif line.startswith("--- "):
            old_path = _git_path(line[4:], "a/")

        elif line.startswith("+++ "):
            new_path = _git_path(line[4:], "b/")
            if new_path == "/dev/null" and old_path:
                current_file = {
                    "path": old_path,
                    "side": "old",
                    "hunks": [],
                    "renamed_from": None,
                }
            else:
                is_rename = (
                    old_path is not None
                    and old_path != "/dev/null"
                    and old_path != new_path
                )
                current_file = {
                    "path": new_path,
                    "side": "new",
                    "hunks": [],
                    "renamed_from": old_path if is_rename else None,
                    "new_file": old_path == "/dev/null",
                }

        elif line.startswith("@@ "):
            if current_hunk is not None and current_file is not None:
                current_file["hunks"].append(current_hunk)
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            if m:
                old_start = int(m.group(1))
                new_start = int(m.group(2))
                use_old_side = (
                    current_file is not None and current_file["side"] == "old"
                )
                start = old_start if use_old_side else new_start
                current_hunk = {
                    "start_line": start,
                    "end_line": start - 1,
                    "content": [],
                    "added": [],
                }

        elif current_hunk is not None:
            side = current_file["side"] if current_file is not None else "new"
            if side == "old":
                if line.startswith("-") or line.startswith(" "):
                    current_hunk["content"].append(line[1:])
                    current_hunk["end_line"] += 1
            else:
                if line.startswith("+") or line.startswith(" "):
                    if line.startswith("+"):
                        current_hunk["added"].append(len(current_hunk["content"]))
                    current_hunk["content"].append(line[1:])
                    current_hunk["end_line"] += 1

    if current_hunk is not None and current_file is not None:
        current_file["hunks"].append(current_hunk)
    if current_file is not None:
        files.append(current_file)

    return {"base_ref": base_ref, "round": round, "files": files}


def snippet_fingerprint(content_lines: list[str]) -> str:
    """Compute sha1 fingerprint of normalized snippet content.

    Normalization collapses whitespace runs to single spaces and strips
    leading/trailing whitespace per line, making the fingerprint insensitive
    to indentation changes and trailing spaces.
    """
    normalized = " ".join(
        " ".join(line.split()) for line in content_lines if line.strip()
    )
    digest = hashlib.sha1(normalized.encode(), usedforsecurity=False).hexdigest()
    return "sha1:" + digest


def canonical_key(file: str, root_cause_category: str, snippet_fingerprint: str) -> str:
    """Compute sha1 canonical key joining file, root cause category, and fingerprint.

    This is the sole join key for ledger exact-match carry-forward
    (see review-loop-controller SKILL.md Phase B). Must be deterministic
    across rounds for the same inputs — computed here rather than by an LLM.

    Delimiter assumption: inputs are joined with a literal "|". `root_cause_category`
    always comes from the controlled vocabulary in reviewer-domains.md (no "|" chars).
    `file` is a repo-relative path; a path containing a literal "|" byte could in
    theory collide two distinct (file, category) pairs onto the same joined string.
    This mirrors the pre-existing canonical_key formula documented in
    adversarial-review/references/output-schema.md §3.2 — not a new risk introduced
    by moving the computation into this function.
    """
    joined = f"{file}|{root_cause_category}|{snippet_fingerprint}"
    digest = hashlib.sha1(joined.encode(), usedforsecurity=False).hexdigest()
    return "sha1:" + digest


def diff_snippet(
    payload: DiffPayload, file_path: str, start_line: int, end_line: int
) -> list[str]:
    """Extract content lines from a parsed diff payload for a given file/line range."""
    for file in payload["files"]:
        if file["path"] == file_path:
            for hunk in file["hunks"]:
                if hunk["start_line"] <= start_line and hunk["end_line"] >= end_line:
                    offset = start_line - hunk["start_line"]
                    length = end_line - start_line + 1
                    return hunk["content"][offset : offset + length]
    return []


def count_added_lines(diff_text: str) -> int:
    """Count added (inserted) lines in raw unified git diff text.

    Counts lines beginning with '+' that appear inside a hunk body, excluding
    the '+++ ' file header. Mirrors parse_diff's state machine: a '+++ ' header
    always precedes the first '@@' marker (so in_hunk is False there), while an
    added code line whose own content starts with '+' (rendered '++...') falls
    inside a hunk and is counted. Context, removed, and metadata lines are not
    counted. Operates on raw diff text because parse_diff() discards the leading
    +/-/space marker.
    """
    count = 0
    in_hunk = False
    for line in _diff_lines(diff_text):
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@ "):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            count += 1
    return count


def extract_shared_symbols(payload: DiffPayload) -> list[SharedSymbol]:
    """Find path literals and config attributes shared across two or more diff files.

    Returns symbols that appear in 2+ different changed files — these are candidates
    for cross-file aliasing bugs where both files operate on the same runtime resource.
    """
    path_files: dict[str, set[str]] = {}
    config_files: dict[str, set[str]] = {}

    for file in payload["files"]:
        if file["side"] == "old":
            continue
        file_path = file["path"]
        if file_path is None:
            continue
        for hunk in file["hunks"]:
            text = "\n".join(hunk["content"])
            for m in _PATH_LITERAL_RE.finditer(text):
                val = m.group(2)
                if "://" not in val:
                    path_files.setdefault(val, set()).add(file_path)
            for m in _CONFIG_ATTR_RE.finditer(text):
                val = m.group("attr")
                config_files.setdefault(val, set()).add(file_path)

    symbols: list[SharedSymbol] = []
    for val, files in sorted(path_files.items()):
        if len(files) >= 2:
            symbols.append(
                {
                    "value": val,
                    "kind": "path_literal",
                    "files": sorted(files),
                    "note": (
                        f'Path literal "{val}" appears in {len(files)} changed files. '
                        "Changes to one may silently affect the other."
                    ),
                }
            )
    for val, files in sorted(config_files.items()):
        if len(files) >= 2:
            symbols.append(
                {
                    "value": val,
                    "kind": "variable_reference",
                    "files": sorted(files),
                    "note": (
                        f'Config reference "{val}" appears in'
                        f" {len(files)} changed files. "
                        "Both files operate on the same runtime value"
                        " — verify aliasing intent."
                    ),
                }
            )
    return symbols
