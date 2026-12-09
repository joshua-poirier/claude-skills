"""Phase 3 bookkeeping: sort, APR IDs, identity hashes, ledger, findings, report."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, cast

TIERS = ("critical", "high", "medium", "low", "info")
ALL_REVIEWERS = {"completeness", "feasibility", "alternatives", "scope", "risk"}


_SLUG_ROW = re.compile(r"^\|\s*`([a-z0-9]+(?:-[a-z0-9]+)+)`\s*\|", re.MULTILINE)


def load_vocabulary(path: str | Path) -> set[str]:
    slugs = set(_SLUG_ROW.findall(Path(path).read_text(encoding="utf-8")))
    if not slugs:
        raise ValueError(f"no slugs found in {path}")
    return slugs


def normalize(s: str) -> str:
    return " ".join(s.split())


def _sha1(s: str) -> str:
    return hashlib.sha1(s.encode(), usedforsecurity=False).hexdigest()


def identity(section: str, category: str, excerpt: str) -> tuple[str, str]:
    raw = _sha1(normalize(excerpt))
    return f"sha1:{raw}", f"sha1:{_sha1(f'{section}|{category}|{raw}')}"


def _render(i: dict[str, Any]) -> str:
    loc = i["location"]
    srcs = ", ".join(f"{s['reviewer']} ({s['source_issue_id']})" for s in i["sources"])
    return (
        f"**{i['id']}** | {i['root_cause_category']} | {loc['section'] or '(none)'}\n"
        f'> "{loc["excerpt"]}"\n**{i["title"]}**\n{i["explanation"]}\n'
        f"Suggestion: {i['suggestion']}\nSources: {srcs}\n"
    )


def build(
    meta: dict[str, Any],
    run: dict[str, Any],
    ticket: int | None,
    raised: dict[str, int],
    vocabulary: set[str] | None = None,
) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], str | None, list[dict[str, Any]]
]:
    reviewers: Any = run["reviewers"]
    if isinstance(reviewers, str):
        reviewers = [reviewers]
    if not isinstance(reviewers, list) or not all(
        isinstance(r, str) for r in cast("list[Any]", reviewers)
    ):
        raise ValueError("run.json reviewers must be a string or a list of strings")
    run = {**run, "reviewers": reviewers}
    curated = meta["curated_issues"]
    if not isinstance(curated, list):
        raise TypeError("curated_issues must be a list")
    issues = cast("list[dict[str, Any]]", curated)
    for i in issues:
        if i["severity"] not in TIERS:
            raise ValueError(f"unknown severity {i['severity']!r}")
    issues = sorted(issues, key=lambda i: TIERS.index(i["severity"]))
    ledger: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    for seq, i in enumerate(issues, 1):
        loc = i["location"]
        section = loc.get("section")
        section = section if isinstance(section, str) else ""
        if vocabulary is not None and i.get("root_cause_category") not in vocabulary:
            unknown.append(
                {
                    "id": f"APR-{run['run_id']}-{seq:03d}",
                    "slug": i.get("root_cause_category") or "",
                }
            )
        fp, key = identity(section, i["root_cause_category"], loc["excerpt"])
        core = {
            "id": f"APR-{run['run_id']}-{seq:03d}",
            "root_cause_category": i["root_cause_category"],
            "severity": i["severity"],
            "title": i["title"],
            "explanation": i["explanation"],
            "suggestion": i["suggestion"],
        }
        place = {"section": section, "excerpt": loc["excerpt"]}
        findings.append({**core, "location": place})
        ledger.append(
            {
                **core,
                "canonical_key": key,
                "location": {**place, "excerpt_fingerprint": fp},
                "sources": i["sources"],
                "status": "open",
                "first_seen_round": 1,
                "last_seen_round": 1,
            }
        )
    if not ledger:
        return ledger, findings, None, unknown

    out = (
        f"## Adversarial Plan Review — Findings\nRun: {run['run_id']} | "
        f"Plan: {run['plan_path']} | Mode: {run['mode']}\n"
        f"{len(ledger)} issues found\n"
    )
    for tier in TIERS:
        group = [r for r in ledger if r["severity"] == tier]
        if group:
            out += f"\n### {tier.title()} ({len(group)})\n"
            out += "\n".join(_render(r) for r in group)
    named = {s["reviewer"] for r in ledger for s in r["sources"]}
    out += "\n---\n### Per-Reviewer Breakdown\n- triage: "
    out += f"{raised.get('triage', 0)} issues raised (orientation context only"
    out += " — not independently curated)\n"
    for r in run["reviewers"]:
        m = sum(any(s["reviewer"] == r for s in x["sources"]) for x in ledger)
        out += f"- {r}: {raised.get(r, 0)} issues raised → {m} curated\n"
    out += f"\n### Round Summary\n{meta['round_summary']}\n\n---\n"
    out += f"Re-run: /adversarial-plan-review {run['plan_path']}"
    if ticket is not None:
        out += f" --ticket {ticket}"
    if run["mode"] == "dry-run":
        out += " --dry-run"
    used = [r for r in run["reviewers"] if r in named]
    if set(run["reviewers"]) != ALL_REVIEWERS and used:
        out += f" --reviewers {','.join(used)}"
    return ledger, findings, out + "\n", unknown


def _load_meta(path: str) -> Any:
    text = Path(path).read_text(encoding="utf-8").strip()
    lines = text.splitlines()
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1] == "```":
        text = "\n".join(lines[1:-1])
    return json.loads(text)


def _dump(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--meta-critic", required=True)
    ap.add_argument("--run-json", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--ticket", type=int)
    ap.add_argument("--vocabulary")
    ap.add_argument("--raised", action="append", default=[])
    args = ap.parse_args(argv)
    try:
        meta = _load_meta(args.meta_critic)
        run = json.loads(Path(args.run_json).read_text(encoding="utf-8"))
        raised: dict[str, int] = {}
        for item in args.raised:
            name, count = item.split("=")
            raised[name.strip()] = int(count)
        vocabulary = load_vocabulary(args.vocabulary) if args.vocabulary else None
        ledger, findings, report, unknown = build(
            meta, run, args.ticket, raised, vocabulary
        )
        out = Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        _dump(out / "ledger.json", ledger)
        _dump(out / "findings.json", findings)
        if report is None:
            (out / "findings-report.md").unlink(missing_ok=True)
        else:
            (out / "findings-report.md").write_text(report, encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"build_ledger: {exc}", file=sys.stderr)
        return 2
    by_sev = {t: sum(r["severity"] == t for r in ledger) for t in TIERS}
    print(
        json.dumps(
            {
                "total": len(ledger),
                "unknown_slugs": unknown,
                "by_severity": by_sev,
                "ledger": str((out / "ledger.json").resolve()),
                "findings": str((out / "findings.json").resolve()),
                "report": str((out / "findings-report.md").resolve())
                if report is not None
                else None,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
