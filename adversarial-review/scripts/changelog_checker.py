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


def extract_module_names(items: list[str]) -> list[str]:
    """Extract backtick-quoted Python module paths (contains at least one dot, no ://)."""
    pattern = re.compile(r'`([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)+)`')
    seen: set[str] = set()
    results: list[str] = []
    for item in items:
        for match in pattern.finditer(item):
            name = match.group(1)
            if '://' in name:  # defense-in-depth: unreachable with current regex
                continue
            if name not in seen:
                seen.add(name)
                results.append(name)
    return results


def extract_entrypoint_groups(items: list[str]) -> list[str]:
    """Extract entry-point group names when item contains 'entry-point'/'entry_point'/'entry point'."""
    ep_keyword = re.compile(r'entry[_\- ]points?', re.IGNORECASE)
    name_pattern = re.compile(r'`([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)+)`')
    seen: set[str] = set()
    results: list[str] = []
    for item in items:
        if not ep_keyword.search(item):
            continue
        for match in name_pattern.finditer(item):
            name = match.group(1)
            if name not in seen:
                seen.add(name)
                results.append(name)
    return results
