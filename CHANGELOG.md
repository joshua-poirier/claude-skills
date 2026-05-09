<!--next-version-->
### Added
- **adversarial-review:** Post-apply re-review pass (Phase C4) — after each apply-mode implementer round, a lightweight generalist pass inspects the implementer's diff for correctness regressions introduced by the fix. Findings are validated against the controlled `root_cause_category` vocabulary, deduplicated via `canonical_key`, and appended to the ledger before convergence is recomputed.
