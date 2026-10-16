"""Guard against skill-argument substitution in SKILL.md shell snippets (#497).

Claude Code replaces `$1`, `${1}`, `$ARGUMENTS` (and `$ARGUMENTS[N]`) in a SKILL.md
body with the invocation's argument before the agent reads it, so an
`awk '{print $1}'` in a bash snippet silently becomes `awk '{print 340}'`.
Use `cut`/`head` or another form that avoids a literal `$<digit>`.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SUBSTITUTION = re.compile(r"\$\{?[0-9]|\$ARGUMENTS")

# (relative path, substring): suppresses a hit if the substring is in that line.
ALLOWLIST: set[tuple[str, str]] = set()


def test_no_argument_substitution_tokens_in_skill_bodies() -> None:
    skills = sorted(REPO_ROOT.glob("*/skills/*/SKILL.md"))
    rels = {p.relative_to(REPO_ROOT).as_posix() for p in skills}
    assert "epic-pickup/skills/epic-pickup/SKILL.md" in rels, (
        "SKILL.md glob found nothing"
    )

    used: set[tuple[str, str]] = set()
    hits: list[str] = []
    for path in skills:
        rel = path.relative_to(REPO_ROOT).as_posix()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not SUBSTITUTION.search(line):
                continue
            allowed = {e for e in ALLOWLIST if e[0] == rel and e[1] in line}
            if allowed:
                used |= allowed
            else:
                hits.append(f"{rel}:{n}: {line.strip()}")

    assert not hits, (
        "Claude Code substitutes `$<digit>`/`$ARGUMENTS` in SKILL.md bodies; rewrite "
        "(e.g. `cut -f1` instead of `awk '{print $1}'`) or add to ALLOWLIST:\n"
        + "\n".join(hits)
    )
    assert ALLOWLIST <= used, f"stale ALLOWLIST entries: {sorted(ALLOWLIST - used)}"


def test_regex_flags_and_ignores_expected_forms() -> None:
    for s in ("awk '{print $1}'", "echo ${1}", "echo $ARGUMENTS", "$ARGUMENTS[0]"):
        assert SUBSTITUTION.search(s), s
    for s in ('x="$(date)"', "echo $$", "echo ${VAR}", "echo $HOME"):
        assert not SUBSTITUTION.search(s), s
