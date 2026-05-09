# adversarial-review/scripts

Python helper scripts used by the adversarial-review plugin. These are **bundled with the plugin** — they live here and are resolved relative to the plugin's install location, not the repository being reviewed.

## Scripts

| Script | Purpose |
|--------|---------|
| `normalize_diff.py` | Parses raw `git diff` output into the structured `DiffPayload` used by all reviewers. Required by `context-builder`. |
| `check_deletion_integrity.py` | Detects files marked as deleted in the diff that are still present in the git index (merge-reintroduced paths). |
| `changelog_checker.py` | Detects inconsistencies between `CHANGELOG.md` entries and actual repository state. |
| `extract_acceptance_criteria.py` | Parses acceptance criteria from linked GitHub issue bodies. |
| `resolve_base_ref.py` | Resolves git base refs for diff computation. |

## Setup

These scripts are included when you install the adversarial-review plugin. If a script is reported as missing:

1. Verify the plugin is installed: `ls ~/.claude/plugins/` (or your configured plugin directory).
2. Re-install the plugin if the `adversarial-review/scripts/` directory is absent.
3. If running from a local clone, ensure you are in or have access to the plugin directory, not just the repository under review.

## Tests

```bash
cd adversarial-review/scripts
pytest tests/ -v
```
