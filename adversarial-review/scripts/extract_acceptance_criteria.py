import json
import re
import subprocess  # nosec B404


def extract_linked_issue_number(commit_messages: str | None) -> int | None:
    """Extract first linked issue number from recent commit messages.

    Pattern: (Closes|Fixes|Refs) #<number>
    Returns the issue number or None if not found.
    """
    if not commit_messages:
        return None
    pattern = r"(?:Closes|Fixes|Refs)\s+#(\d+)"
    match = re.search(pattern, commit_messages, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def fetch_issue_body(issue_number: int) -> str | None:
    """Fetch issue body via gh CLI.

    Returns None if gh is unavailable, unauthenticated, or issue not found.
    """
    try:
        result = subprocess.run(  # nosec B603 B607
            ["gh", "issue", "view", str(issue_number), "--json", "body"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        return data.get("body")
    except (
        FileNotFoundError,
        json.JSONDecodeError,
        subprocess.TimeoutExpired,
        OSError,
    ):
        # gh not found, JSON parse error, timeout, or other OS error
        return None


def get_acceptance_criteria(issue_number: int) -> list[str] | None:
    """Fetch acceptance criteria from a linked issue.

    Returns list of criteria or None if unable to fetch/parse.
    """
    body = fetch_issue_body(issue_number)
    if body is None:
        return None

    from normalize_diff import parse_acceptance_criteria

    criteria = parse_acceptance_criteria(body)
    return criteria if criteria else None
