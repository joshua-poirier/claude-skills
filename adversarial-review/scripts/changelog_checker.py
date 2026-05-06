import re


def parse_changelog(text: str) -> list[str]:
    """Extract bullet items from ### Removed under ## [Unreleased] (or ## Unreleased)."""
    if not text:
        return []

    lines = text.splitlines()
    in_unreleased = False
    in_removed = False
    items: list[str] = []

    for line in lines:
        stripped = line.strip()

        # Match ## [Unreleased] or ## Unreleased (case-insensitive, optional brackets)
        if re.match(r'^##\s+\[?unreleased\]?$', stripped, re.IGNORECASE):
            in_unreleased = True
            in_removed = False
            continue

        # Any other ## heading ends the unreleased section
        if re.match(r'^##\s+', stripped) and not re.match(r'^###', stripped):
            if in_unreleased:
                break
            continue

        if not in_unreleased:
            continue

        # ### Removed heading (case-insensitive)
        if re.match(r'^###\s+removed$', stripped, re.IGNORECASE):
            in_removed = True
            continue

        # Any other ### (or deeper) heading ends the Removed sub-section
        if re.match(r'^#{3,}\s+', stripped):
            in_removed = False
            continue

        if in_removed and stripped.startswith('- '):
            items.append(stripped[2:])

    return items
