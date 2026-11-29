# Contributing to Indexa

## Language

All project artifacts are written in **English**:

- documentation, design notes, and READMEs
- code comments and commit messages
- branch names, issue reports, and pull requests
- architecture decision records (ADRs) and review comments

English is the shared language for contributors across countries and time zones. Keep it consistent even in small changes.

## Trunk-based development

Indexa uses trunk-based development.

- **`main` is the only long-lived branch and must stay releasable.**
- Commit small, complete changes directly to `main`. When a change needs isolation, use a short-lived branch and merge it within one to two days.
- Do not create long-lived `develop`, `release`, or per-feature branches.
- Do not land half-finished behavior. Incomplete work stays behind a feature flag or is not merged.
- Keep `main` green. CI must pass before a change lands; if it breaks, fix forward or revert immediately.
- Rebase before merging. Do not merge a long-lived branch back into `main`.
- Release from tags on `main`.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/) in English, imperative mood:

```text
feat(ingest): detect file moves by native file id
fix(retrieval): apply knowledge base scope to vector queries
docs(adr): record citation anchor decision
refactor(storage): extract sqlite repository
test(isolation): add cross-kb canary suite
chore(deps): update qdrant client
```

Keep the subject under 72 characters. Use the body to explain **why**, not what.

## Pull requests

- Keep each pull request focused on one change; split unrelated work.
- Describe the problem, the approach, and the evidence used to verify it.
- Reference the ADR when the change implements an architectural decision.
- Squash merge short-lived branches so `main` keeps a linear, readable history.

## Architecture decision records

Architectural decisions are recorded in `docs/adr/` as numbered Markdown files:

```text
docs/adr/0001-single-core-architecture.md
docs/adr/0002-knowledge-base-isolation.md
```

Each ADR states the context, the decision, the alternatives considered, and the consequences. Superseded ADRs are kept and marked as superseded rather than deleted.

## Code quality

- Formatters and linters are enforced in CI; do not merge around them.
- New behavior requires tests. Bug fixes include a regression test.
- Public interfaces and data models are documented in English.
- Security-sensitive changes (isolation, authentication, file handling, model providers) require an explicit review note describing the threat considered.

## License

By contributing, you agree that your contributions are licensed under the Apache License, Version 2.0 (see [LICENSE](LICENSE)).
