---
name: show-pr-link-after-push
description: >-
  Before every git push, run Prettier (and ESLint prettier/prettier) on outgoing
  JS/TS/CSS files so CI with CI=true does not fail to compile. After a successful
  push of a feature branch, show a GitHub compare/PR URL. Use when the user asks
  to push, after git push succeeds, or when finishing a commit+push workflow.
---

# Prettier before push, then PR link

## When

Apply whenever the user asks to **push**, you are about to `git push`, or you
finish a commit+push workflow.

## Before push (required)

Do this **before** `git push`. Do not skip because the last commit already
passed locally, or because the prettier issue looks unrelated.

Also run ESLint on the whole driver UI before `git push`, as in
`verify-start-page-before-push`. `npm run lint` in `src-js/react` is
`eslint ./src --max-warnings 0` and matches the CI build. A missing import is
not a compile error when a file disables ESLint, and `/start` crashes only
while a session is in progress.

1. Collect outgoing files (union, unique):
   - `git diff --name-only`
   - `git diff --cached --name-only`
   - `git diff --name-only @{u}...HEAD` when upstream exists
2. Keep Prettier-relevant paths: `*.js`, `*.jsx`, `*.ts`, `*.tsx`, `*.css`,
   `*.json` (not lockfiles). Skip unrelated dirty files that are not going out.
3. If the list is empty, skip Prettier and still run `npm run lint` in
   `src-js/react` when that app is part of the repo.
4. Format from the package that owns the files.
   - **activecharge React** (`src-js/react/`): run from that directory with
     paths relative to it:
     ```bash
     npx prettier --write <files>
     CI=true npx eslint <files>
     ```
     `CI=true` matches GitHub Actions: Prettier findings are **errors**, not
     warnings (`prettier/prettier`, e.g. wrap `a[b] ?? null` in parens inside
     a ternary).
     Then lint **every** file, not only the outgoing ones:
     ```bash
     npm run lint
     ```
     Do not push if this fails. Do not add a file-level `/* eslint-disable */`.
   - Other packages: `npx prettier --write` from the nearest `package.json`
     that depends on `prettier`. If that package uses `eslint-plugin-prettier`,
     also run `CI=true npx eslint` on the same files.
5. If format/lint changed files:
   - Include them in the commit you are about to create, **or**
   - If already committed, make a **new** commit for the format fix (do not
     `--amend` unless the user asked and amend rules allow it).
6. **Do not push** until Prettier/ESLint on those files is clean.

## After a successful push

Apply **every time** a `git push` succeeds on a non-default branch.

Do **not** skip this even if a PR already exists, `gh` is missing, or the user
did not ask for a PR.

1. Resolve repo + branch:
   - remote: `git remote get-url origin`
   - branch: `git branch --show-current`
   - default base: `main` (use `master` only if `main` does not exist)
2. Prefer an existing PR URL: `gh pr view --json url -q .url`
3. If no PR exists (or `gh` fails), build:

```text
https://github.com/<owner>/<repo>/compare/<base>...<branch>?expand=1
```

Parse `owner/repo` from `origin` (`git@github.com:owner/repo.git` or
`https://github.com/owner/repo.git`).

4. In the reply, **always** include the link:

```markdown
Создать PR: https://github.com/<owner>/<repo>/compare/<base>...<branch>?expand=1
```

If an open PR already exists:

```markdown
PR: <pr-url>
```

## Do not

- Create the PR unless the user explicitly asks
- Open a browser automatically
- Omit the link because push output already mentioned the branch
- Push with known `prettier/prettier` or ESLint failures
- Skip `npm run lint` on `src-js/react` because the diff is small
