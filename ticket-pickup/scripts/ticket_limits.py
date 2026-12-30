"""Extract a ticket's binding limits (Out of scope sections, do-not sentences)."""

import re

OOS_BUDGET = 1800
DONOT_BUDGET = 1000
MAX_SENTENCE = 500
MARKER = "[truncated]"

_OOS_HEADING = re.compile(
    r" {0,3}(#{1,6})(?!#)[^\w\n]*out[\s-]+of[\s-]+scope\b", re.IGNORECASE
)
_HEADING = re.compile(r" {0,3}(#{1,6})\s")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_SPLIT = re.compile(r"(?<=[.!?])\s+|\n")
_LIST_ITEM = re.compile(r"(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
_OPENS = re.compile(
    r"(?:^|[;:,(\-–—])\W{0,20}(?:(?:and|but|then|so|please|also|just|always)\s+)*"
    r"(?:do\s+not|don[’']t|never)\b"
    r"|\b(?:must|should|shall)\s+never\b"
    # bare "never" after a joiner or in an if-clause is usually descriptive
    r"|\b(?:also|please|and|but|or|then|so)\s+(?:do\s+not|don[’']t)\b"
    r"|^\W{0,20}if\b[^.!?]*?\b(?:do\s+not|don[’']t)\b",
    re.IGNORECASE,
)
_MUST_NOT = re.compile(r"\bmust not\b", re.IGNORECASE)


def _out_of_scope_lines(text: str) -> list[str]:
    out: list[str] = []
    level = 0
    fence = ""
    for line in text.splitlines():
        if m := _FENCE.match(line):
            mark = m.group(1)
            if not fence:
                fence = mark
            elif (
                mark[0] == fence[0] and len(mark) >= len(fence) and not line.strip(mark)
            ):
                fence = ""
        elif not fence:
            heading = _HEADING.match(line)
            if heading and level and len(heading.group(1)) <= level:
                level = 0
            oos = _OOS_HEADING.match(line)
            if oos:
                level = len(oos.group(1))
                continue
        if level and line.strip():
            out.append(line.rstrip())
    return out


def _do_not_sentences(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for raw in _SPLIT.split(text):
        s = raw.strip()
        if m := _LIST_ITEM.match(s):
            s = s[m.end() :]
        head = s[:MAX_SENTENCE]
        if s and (_OPENS.search(head) or _MUST_NOT.search(head)):
            seen.setdefault(s)
    return list(seen)


def _fill(items: list[str], budget: int, prefix: str) -> str:
    out: list[str] = []
    used = 0
    for item in items:
        cost = len(prefix) + len(item) + 1
        if used + cost > budget:
            if not out:
                out.append(prefix + item[: max(budget - len(prefix) - 1, 0)])
            out.append(MARKER)
            break
        out.append(prefix + item)
        used += cost
    return "\n".join(out) + "\n" if out else ""


def extract_limits(ticket_text: str) -> str:
    oos = _fill(_out_of_scope_lines(ticket_text), OOS_BUDGET, "")
    do_not = _fill(_do_not_sentences(ticket_text), DONOT_BUDGET, "- ")
    return (f"Out of scope:\n{oos}" if oos else "") + (
        f"Do-not sentences:\n{do_not}" if do_not else ""
    )
