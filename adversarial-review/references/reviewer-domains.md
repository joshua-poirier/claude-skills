# Reviewer Domains — Controlled Vocabulary for `root_cause_category`

**This vocabulary is mandatory.** The meta-critic MUST select `root_cause_category` values exclusively from the slugs defined in this document. Ad-hoc strings break cross-round deduplication because the controller computes:

```
canonical_key = sha1(file + "|" + root_cause_category + "|" + snippet_fingerprint)
```

(`|` is a literal pipe character used as a delimiter between components.)

The vocabulary is intentionally specific — use `authz-missing-resource-check`, not `auth` or `authz`. When no slug fits precisely, select the closest match and note the mismatch in `conflicts_resolved` (meta-critic) or in the `explanation` field (reviewer).

---

## Security — auth/authz

| Value | Meaning |
|---|---|
| `authz-missing-resource-check` | Resource-level authorization not enforced |
| `authz-broken-access-control` | Wrong privilege level accepted |
| `authn-missing-authentication` | Endpoint or action requires no authentication |
| `authn-weak-credential-handling` | Weak password storage, token exposure, or insecure session |

---

## Security — injection

| Value | Meaning |
|---|---|
| `injection-sql` | SQL injection via unsanitised input |
| `injection-command` | OS command injection / shell injection |
| `injection-xss` | Cross-site scripting |
| `injection-path-traversal` | Path traversal to unintended files |
| `injection-template` | Server-side template injection |
| `injection-ldap` | LDAP injection |

---

## Security — secrets/crypto

| Value | Meaning |
|---|---|
| `secrets-hardcoded` | Secret, key, or credential hardcoded in source |
| `secrets-logging` | Secret printed or logged to output |
| `crypto-weak-algorithm` | Broken or deprecated cryptographic algorithm (MD5, SHA1, DES) |
| `crypto-missing-validation` | Signature, MAC, or certificate not verified |
| `crypto-weak-random` | Non-cryptographic RNG used for security-sensitive purpose |

---

## Security — request/network

| Value | Meaning |
|---|---|
| `request-ssrf` | Server-side request forgery |
| `request-cors-misconfiguration` | Overly permissive CORS policy |
| `request-open-redirect` | Unvalidated redirect destination |

---

## Security — deserialization

| Value | Meaning |
|---|---|
| `deserialization-unsafe` | Untrusted data deserialised with an unsafe format (pickle, yaml.load) |

---

## Security — missing controls

| Value | Meaning |
|---|---|
| `missing-control-encryption-in-transit` | Resource lacks enforcement of encrypted transport (TLS/HTTPS) when the platform provides a mechanism to require it |
| `missing-control-encryption-at-rest` | Database, queue, or volume lacks encryption-at-rest when platform supports it |
| `missing-control-iam-wildcard` | IAM role or policy uses `*` resource or `*` action |

---

## Correctness

| Value | Meaning |
|---|---|
| `correctness-logic-error` | Algorithm or condition is logically wrong |
| `correctness-off-by-one` | Loop or slice boundary off by one |
| `correctness-null-handling` | Missing None/null/zero check causing crash or wrong result |
| `correctness-error-handling` | Error ignored, swallowed, or mishandled |
| `correctness-race-condition` | Concurrency issue or TOCTOU flaw |
| `correctness-type-mismatch` | Wrong type passed or implicit coercion causes incorrect behaviour |
| `correctness-unhandled-edge-case` | Input boundary or edge case not handled |

---

## Maintainability

| Value | Meaning |
|---|---|
| `maintainability-dead-code` | Unreachable or unused code |
| `maintainability-naming` | Misleading, ambiguous, or inconsistent naming |
| `maintainability-complexity` | Function/method is too complex (high cyclomatic complexity) |
| `maintainability-duplication` | Copy-paste duplication that should be extracted |
| `maintainability-missing-test` | Obvious behaviour change with no accompanying test |

---

## Performance

| Value | Meaning |
|---|---|
| `performance-quadratic-loop` | O(n²) or worse algorithm where better exists |
| `performance-repeated-io` | I/O call (network, disk, DB) inside a loop that could be batched |
| `performance-memory-leak` | Resource acquired but not released |
| `performance-unnecessary-allocation` | Excessive object creation in hot path |

---

## Architecture

| Value | Meaning |
|---|---|
| `architecture-layer-violation` | Code bypasses an abstraction layer |
| `architecture-dependency-direction` | Wrong dependency direction |
| `architecture-missing-interface` | Concrete type used where interface/protocol prescribed |
| `architecture-god-object` | Class or module accumulates unrelated responsibilities |
| `architecture-circular-dependency` | Circular import or dependency cycle introduced |
| `architecture-schema-migration-missing` | Database schema changed without a migration file |
| `architecture-api-contract-violation` | Change violates the documented API contract |
