---
name: vtpush
description: >-
  Lint and test today's git changes, then push. Use when the user runs /vtpush,
  says vtpush, or asks to check today's changes and push.
disable-model-invocation: true
---

# /vtpush

Lint and test files changed today in each git repo under the workspace, then push. Do not push if a check you started fails.

## Scope

Find every git repo under the workspace (`git rev-parse --show-toplevel` from the workspace root and from known project folders). Skip nested duplicates.

In each repo, collect today's paths:

```bash
git log --since="$(date +%Y-%m-%d) 00:00:00" --name-only --pretty=format:
```

Also include `git diff --name-only` and `git diff --cached --name-only` when those files are part of the commits you will push. Do not stage unrelated dirty files, local DB config, or secrets (`.env`, `db.py` host switches, keystores, `key.properties`).

## Checks

Run only the tools the package already depends on. Use `./node_modules/.bin/<tool>`. Do not `npx` a newly downloaded Prettier; a newer Prettier rewrites whole files.

- `*.js`, `*.jsx`, `*.ts`, `*.tsx`, `*.css`, `*.json` (not lockfiles): if `package.json` depends on `prettier`, run `prettier --write` on those files from that package, then `CI=true` ESLint. If there is no Prettier dependency, run only the local ESLint.
- Python: the project's venv `pytest` on today's `test_*.py` / `*_test.py` files.
- Java: `./gradlew test --tests <TouchedTest>` for today's `*Test.java` classes. If Gradle cannot resolve plugins, say so and do not treat that as a code failure.

ESLint errors that already exist on `HEAD` for a file, and that CI does not run, do not block the push. New errors on lines you changed do block it.

If a formatter changes files, make a new commit. Do not amend unless the user asked and the amend rules allow it.

## Push

Push each repo that has unpushed commits. Do not force-push. After each successful push of a non-default branch, follow the `show-pr-link-after-push` skill and include the PR or compare URL in the reply.
