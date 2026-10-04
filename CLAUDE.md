# claude-skills

## Commit messages

Releases are cut by `python-semantic-release` on every merge to `main`
(`.github/workflows/release.yml`), using the conventional commit parser. A
release happens only if a commit since the last tag has a `feat`, `fix`,
`perf`, or `refactor` type. Commits like `epic-pickup: do thing` are ignored,
and the run succeeds having released nothing.

- Start every commit subject with `<type>(<scope>): `, e.g.
  `fix(epic-pickup): detach at origin/main for first node`. Scope is the plugin
  directory (`ticket-pickup`, `epic-pickup`, `adversarial-review`, ...).
- Use `feat` for new behavior, `fix` for bug fixes, `refactor`/`perf` as
  named. `docs`, `test`, `ci`, and `chore` do not trigger a release.
- Use the same format for the PR title, because squash merges use it as the
  commit subject.
- Merges are not always squashed, so each commit in a branch is parsed on its
  own. At least one commit in a branch that should ship must be `feat`/`fix`.
