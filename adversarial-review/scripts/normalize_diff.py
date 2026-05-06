import hashlib
import re
from typing import NotRequired, TypedDict


class HunkEntry(TypedDict):
    start_line: int
    end_line: int
    content: list[str]


class FileEntry(TypedDict):
    path: str | None
    side: str
    hunks: list[HunkEntry]
    renamed_from: str | None


class DiffPayload(TypedDict):
    base_ref: str
    round: int
    files: list[FileEntry]
    acceptance_criteria: NotRequired[list[str]]


def parse_acceptance_criteria(issue_body: str) -> list[str]:
    """Extract acceptance criteria checklist items from issue body markdown.

    Looks for lines matching '- [ ] <text>' under an '## Acceptance Criteria'
    heading, or top-level '- [ ]' checklist items if no heading exists.
    Returns empty list if none found.
    """
    if not issue_body:
        return []

    lines = issue_body.splitlines()
    criteria = []
    in_acceptance_section = False
    found_heading = False

    for line in lines:
        # Check for any heading
        if line.strip().startswith("##"):
            if line.strip().startswith("## Acceptance Criteria"):
                in_acceptance_section = True
                found_heading = True
            else:
                in_acceptance_section = False
            continue

        # Extract checklist items only if in acceptance section or heading found
        if line.strip().startswith("- [ ]"):
            text = line.strip()[5:].strip()
            # If we found the heading, only extract while in section
            if found_heading:
                if in_acceptance_section:
                    criteria.append(text)
            else:
                # If no heading found yet, collect all checklist items
                criteria.append(text)

    return criteria


def parse_diff(diff_text: str, base_ref: str, round: int) -> DiffPayload:
    """Parse git diff output into a structured payload for reviewer agents."""
    files: list[FileEntry] = []
    current_file: FileEntry | None = None
    current_hunk: HunkEntry | None = None
    old_path: str | None = None
    new_path: str | None = None

    for line in diff_text.splitlines():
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
            raw_path = line[4:]
            old_path = raw_path[2:] if raw_path.startswith("a/") else raw_path

        elif line.startswith("+++ "):
            raw_path = line[4:]
            new_path = raw_path[2:] if raw_path.startswith("b/") else raw_path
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
                }

        elif current_hunk is not None:
            side = current_file["side"] if current_file is not None else "new"
            if side == "old":
                if line.startswith("-") or line.startswith(" "):
                    current_hunk["content"].append(line[1:])
                    current_hunk["end_line"] += 1
            else:
                if line.startswith("+") or line.startswith(" "):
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


# Manual test for parse_acceptance_criteria
if __name__ == "__main__":
    # Test case 1: Body with ## Acceptance Criteria section and multiple items
    test1 = """
## Description
Some description here.

## Acceptance Criteria
- [ ] Feature is implemented correctly
- [ ] All tests pass
- [ ] Documentation is updated

## Other Section
Some other content
"""
    result1 = parse_acceptance_criteria(test1)
    assert result1 == [
        "Feature is implemented correctly",
        "All tests pass",
        "Documentation is updated",
    ], f"Test 1 failed: {result1}"
    print("✓ Test 1 passed: Extraction with heading")

    # Test case 2: Stops at next heading
    test2 = """
## Acceptance Criteria
- [ ] First criteria
- [ ] Second criteria

## Implementation Notes
- [ ] This should not be included
"""
    result2 = parse_acceptance_criteria(test2)
    assert result2 == ["First criteria", "Second criteria"], f"Test 2 failed: {result2}"
    print("✓ Test 2 passed: Stops at next heading")

    # Test case 3: Empty body returns empty list
    test3 = ""
    result3 = parse_acceptance_criteria(test3)
    assert result3 == [], f"Test 3 failed: {result3}"
    print("✓ Test 3 passed: Empty body returns []")

    # Test case 4: No heading, top-level checklist items
    test4 = """
Some description without a heading.
- [ ] Top level item 1
- [ ] Top level item 2

## Some Section
More content
"""
    result4 = parse_acceptance_criteria(test4)
    assert result4 == ["Top level item 1", "Top level item 2"], f"Test 4 failed: {result4}"
    print("✓ Test 4 passed: Top-level items without heading")

    # Test case 5: No criteria found
    test5 = """
## Description
Just a description with no checklist items.

## Other Section
No criteria here either
"""
    result5 = parse_acceptance_criteria(test5)
    assert result5 == [], f"Test 5 failed: {result5}"
    print("✓ Test 5 passed: No criteria found")

    print("\nAll manual tests passed!")
