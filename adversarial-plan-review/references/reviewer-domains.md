# Reviewer Domains — Controlled Vocabulary for `root_cause_category`

**This vocabulary is mandatory.** The meta-critic MUST select `root_cause_category` values exclusively from the slugs defined in this document. Ad-hoc strings break cross-round deduplication because the controller computes:

```
canonical_key = sha1(section + "|" + root_cause_category + "|" + excerpt_fingerprint)
```

(`|` is a literal pipe character used as a delimiter between components.)

The vocabulary is intentionally specific — use `completeness-missing-step`, not `missing` or `incomplete`. When no slug fits precisely, select the closest match and note the mismatch in `conflicts_resolved` (meta-critic) or in the `explanation` field (reviewer).

---

## Completeness

| Value | Meaning |
|---|---|
| `completeness-missing-step` | A required implementation step is absent from the plan |
| `completeness-missing-rollback` | No rollback or recovery steps for a risky operation |
| `completeness-missing-acceptance-criteria` | Success criteria for a task not defined |
| `completeness-missing-dependency` | Inter-task dependency not identified or sequenced |
| `completeness-underspecified-interface` | Interface or contract between components not defined |
| `completeness-missing-observability` | No logging, metrics, or monitoring step for an observable change |

---

## Feasibility

| Value | Meaning |
|---|---|
| `feasibility-time-underestimate` | Task scope is larger than the estimate implies |
| `feasibility-skill-gap` | Plan requires expertise not available to the team |
| `feasibility-external-dependency-risk` | Plan depends on an external system that may be unavailable or unreliable |
| `feasibility-resource-constraint` | Compute, storage, or network constraints not accounted for |
| `feasibility-backward-incompatible` | Change breaks existing consumers with no migration path provided |

---

## Alternatives

| Value | Meaning |
|---|---|
| `alternatives-simpler-approach` | Substantially simpler approach exists for the stated goal |
| `alternatives-reuse-opportunity` | Existing component could fulfil the need without new code |
| `alternatives-standard-pattern` | Well-established pattern or library not considered |
| `alternatives-trade-off-unexplored` | Key design trade-off not evaluated in the plan |

---

## Scope

| Value | Meaning |
|---|---|
| `scope-gold-plating` | Plan includes work not required by the stated goal (YAGNI violation) |
| `scope-scope-creep` | Unrelated changes bundled into the plan |
| `scope-missing-required-work` | Work required to meet the goal is excluded from the plan |
| `scope-premature-abstraction` | Abstraction introduced before sufficient use cases exist |

---

## Risk

| Value | Meaning |
|---|---|
| `risk-data-loss` | Plan step could cause irreversible data loss |
| `risk-security-regression` | Plan introduces or widens a security surface |
| `risk-performance-regression` | Plan likely degrades performance without a mitigation step |
| `risk-no-monitoring` | Observable behavior change introduced with no observability step |
| `risk-migration-not-safe` | Schema or API migration has no fallback or phased rollout |
| `risk-implementation-fragility` | Plan step is more complex, error-prone, or fragile than the plan implies (e.g., undocumented concurrency assumptions, SDK with breaking-change history) |
| `risk-dependency-blocker` | Production delivery depends on an external system or team whose runtime availability is not guaranteed and has no fallback |
