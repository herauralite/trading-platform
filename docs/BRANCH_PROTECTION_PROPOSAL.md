# Proposal: protect `main`

**Status: proposed 2026-12-22 Pacific. Nothing is applied. Only the owner can change repository settings.**

## Why

`main` has no branch protection or ruleset, and it deploys to production. "Exact-head CI and independent review" is written policy, but GitHub does not enforce it. The last twelve merged pull requests have no GitHub review.

One thing blocks a simple fix: **the repository has one collaborator, `herauralite`, and every agent works through it.** GitHub does not let an author approve their own pull request, so requiring an approval today would stop every merge. Review needs a second identity first.

## Rules

Apply to `main`:

| Rule | Setting | Reason |
| --- | --- | --- |
| Pull request required | On | No direct pushes |
| Required checks | `pytest`, `pytest-postgres`, `node-test`, `gitleaks` | They run on every pull request |
| Branch up to date before merging | On | CI ran on the pull request combined with current `main` |
| Force push and deletion | Blocked | Keeps history and rollback points |
| Conversations resolved | On | Findings cannot be merged past |
| Bypass | None in normal use | An exception should be visible |
| Approvals | 1, after step 2 below | Independent review |
| Dismiss stale approvals, and require approval of the latest push | On, with approvals | The approval covers the exact head |

Add `pytest-postgres-18` once [#328](https://github.com/herauralite/trading-platform/pull/328) is on `main`. Required earlier, it would block every branch that lacks it.

Do **not** require `contracts`, `isolated-browser` or the `disposable` checks yet. They run only when certain paths change, so a pull request that does not touch those paths would wait forever. Three of the draft Guardian workflows in [#330](https://github.com/herauralite/trading-platform/pull/330) also share the name `disposable`, so GitHub cannot tell them apart. Until each has a unique name and reports on every pull request, the reviewer confirms them by hand.

## Order

1. **Now, one collaborator:** everything above except approvals.
2. **Add a reviewer identity:** a second person, or a separate account for an agent that did not write the change. It needs write access for its approval to count. Do not share its credentials with the authoring agent.
3. **Then:** turn on the approval rules.

Until step 3, the reviewer posts a comment with the exact SHA reviewed, the checks seen, and any findings. That is a record, not enforcement.

## Check it works

Use a throwaway branch and never merge it:

- A direct push to `main` is refused.
- A pull request with a failing required check cannot be merged.
- After step 3, the author cannot approve, and a new commit removes an earlier approval.

## Rollback

Set the ruleset to *Disabled* in Settings → Rules. No code or deployment changes. For an urgent production fix, prefer Railway or Vercel rollback to the last good deployment, which does not need a merge. If the owner must bypass, record the reason, SHA and follow-up review in the release issue.
