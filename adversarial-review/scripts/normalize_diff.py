import hashlib
import re


def parse_diff(diff_text: str, base_ref: str, round: int) -> dict:
    """Parse git diff output into a structured payload for reviewer agents."""
    files: list[dict] = []
    current_file: dict | None = None
    current_hunk: dict | None = None

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            if current_hunk is not None and current_file is not None:
                current_file["hunks"].append(current_hunk)
                current_hunk = None
            if current_file is not None:
                files.append(current_file)
            current_file = None

        elif line.startswith("+++ "):
            raw_path = line[4:]
            path = raw_path[2:] if raw_path.startswith("b/") else raw_path
            current_file = {"path": path, "side": "new", "hunks": []}

        elif line.startswith("@@ "):
            if current_hunk is not None and current_file is not None:
                current_file["hunks"].append(current_hunk)
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            if m:
                start = int(m.group(1))
                current_hunk = {
                    "start_line": start,
                    "end_line": start - 1,
                    "content": [],
                }

        elif current_hunk is not None:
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
    return "sha1:" + hashlib.sha1(normalized.encode()).hexdigest()


def diff_snippet(
    payload: dict, file_path: str, start_line: int, end_line: int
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
