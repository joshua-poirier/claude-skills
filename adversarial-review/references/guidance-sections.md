# Generalist Guidance Section Slugs

Every `##` "(when present)" check section and every `###` subsection under
"Edge Case Guidance" in `agents/reviewer-generalist.md` carries a stable
`{#slug}` suffix in its heading. The generalist tags each issue it raises with
`guidance_section`: the slug, copied verbatim from the heading whose check
produced the finding, or `general` when no slugged subsection did (scope
bullets and other unslugged checks). `general` is a value, not a section, so it
is not listed below. Run metrics persist a per-slug count
(`detail.guidance_sections`), so sections that never fire can be found and
considered for conditional loading.

Slugs are never renamed, only retired (removed from this list). A retired or
invented value counts under `unknown` in run metrics.
`tests/test_guidance_section_slugs.py` pins this list to the headings exactly.

## Slugs

- `acceptance-criteria-verification`
- `implementer-changes`
- `dependency-gap`
- `ruff-format-failure`
- `stale-base-overlap`
- `target-conflict`
- `ci-status`
- `repo-convention`
- `reference-file`
- `removed-symbol-callers`
- `out-of-scope-change`
- `empty-collections`
- `cross-file-coupling`
- `cross-file-aliasing`
- `interface-return-values`
- `config-value-guard`
- `airflow-variable-env`
- `cli-flag-comment`
- `pr-description-consistency`
- `cross-skill-spec`
- `narrow-exception-scope`
- `reference-doc-consistency`
- `pep758-syntax`
- `bare-callable-scan`
- `pinned-dep-signature`
- `library-semantics-context7`
- `invariant-test-assertions`
- `css-content-scan`
- `crlf-text-mode`
