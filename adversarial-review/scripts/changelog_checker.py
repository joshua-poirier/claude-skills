import re
import subprocess  # nosec B404
from pathlib import Path


def parse_changelog(text: str) -> list[str]:
    """Extract bullet items from ### Removed under ## [Unreleased] (or ## Unreleased).

    Returns an empty list if no such section is found.
    """
    if not text:
        return []

    lines = text.splitlines()
    in_unreleased = False
    in_removed = False
    items: list[str] = []

    for line in lines:
        stripped = line.strip()

        # Match ## [Unreleased] or ## Unreleased (case-insensitive, optional brackets)
        if re.match(r"^##\s+\[?unreleased\]?$", stripped, re.IGNORECASE):
            in_unreleased = True
            in_removed = False
            continue

        # Any other ## heading ends the unreleased section
        if re.match(r"^##\s+", stripped) and not re.match(r"^###", stripped):
            if in_unreleased:
                break
            continue

        if not in_unreleased:
            continue

        # ### Removed heading (case-insensitive)
        if re.match(r"^###\s+removed$", stripped, re.IGNORECASE):
            in_removed = True
            continue

        # Any other ### (or deeper) heading ends the Removed sub-section
        if re.match(r"^#{3,}\s+", stripped):
            in_removed = False
            continue

        if in_removed and stripped.startswith("- "):
            items.append(stripped[2:])

    return items


def extract_module_names(items: list[str]) -> list[str]:
    """Extract backtick-quoted Python module paths (at least one dot, no ://)."""
    pattern = re.compile(r"`([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)+)`")
    seen: set[str] = set()
    results: list[str] = []
    for item in items:
        for match in pattern.finditer(item):
            name = match.group(1)
            if "://" in name:  # defense-in-depth: unreachable with current regex
                continue
            if name not in seen:
                seen.add(name)
                results.append(name)
    return results


def extract_entrypoint_groups(items: list[str]) -> list[str]:
    """Extract entry-point group names from items containing entry-point keywords."""
    ep_keyword = re.compile(r"entry[_\- ]points?", re.IGNORECASE)
    name_pattern = re.compile(
        r"`([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)+)`"
    )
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


def _module_to_paths(module_name: str) -> list[str]:
    """Convert dot-separated module name to candidate filesystem paths."""
    parts = module_name.replace(".", "/")
    return [f"{parts}.py", f"{parts}/__init__.py"]


def check_module_still_exists(module_name: str) -> str | None:
    """Return message if module path is still tracked in git, else None."""
    paths = _module_to_paths(module_name)
    try:
        result = subprocess.run(  # nosec B603 B607
            ["git", "ls-files"] + paths, capture_output=True, text=True, timeout=10
        )
        tracked = set(result.stdout.splitlines())
        found = [p for p in paths if p in tracked]
        if found:
            return (
                f"CHANGELOG claims `{module_name}` was removed, "
                f"but git still tracks: {', '.join(found)}"
            )
        return None
    except (OSError, subprocess.TimeoutExpired):
        return None


def check_entrypoint_still_registered(group_name: str) -> str | None:
    """Return message if entry-point group still appears in any pyproject.toml."""
    try:
        result = subprocess.run(  # nosec B603 B607
            [
                "grep",
                "-r",
                "--include=pyproject.toml",
                "-l",
                "-F",
                f'project.entry-points."{group_name}"',
                ".",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        files = [f.strip() for f in result.stdout.splitlines() if f.strip()]
        if files:
            return (
                f"CHANGELOG claims `{group_name}` entry-point group was retired, "
                f"but still registered in: {', '.join(files)}"
            )
        return None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _find_changelog(diff_file_paths: list[str]) -> Path | None:
    """Return path to CHANGELOG.md/CHANGES.md — repo root first, then diff files."""
    for name in ("CHANGELOG.md", "CHANGES.md"):
        p = Path(name)
        if p.exists():
            return p
    for f in diff_file_paths:
        p = Path(f)
        if p.name in ("CHANGELOG.md", "CHANGES.md") and p.exists():
            return p
    return None


def run_changelog_checks(diff_file_paths: list[str]) -> list[str]:
    """Find changelog, parse Removed items, run checks, return inconsistencies.

    Entry-point group names are excluded from the module-existence check to avoid
    treating routing keys as Python module paths.
    """
    changelog_path = _find_changelog(diff_file_paths)
    if changelog_path is None:
        return []

    try:
        text = changelog_path.read_text(encoding="utf-8")
    except OSError:
        return []

    items = parse_changelog(text)
    if not items:
        return []

    inconsistencies: list[str] = []

    entrypoint_names = set(extract_entrypoint_groups(items))

    for module_name in extract_module_names(items):
        if module_name in entrypoint_names:
            continue
        msg = check_module_still_exists(module_name)
        if msg:
            inconsistencies.append(msg)

    for group_name in sorted(entrypoint_names):
        msg = check_entrypoint_still_registered(group_name)
        if msg:
            inconsistencies.append(msg)

    return inconsistencies
