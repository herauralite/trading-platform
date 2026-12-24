# Protection for `main`

**Status: step 1 applied on 2026-12-24 at 16:04 UTC, approved by the founder.** Approvals are not required yet. Independent review remains a release requirement.

## In effect

[Ruleset 30436106](https://github.com/herauralite/trading-platform/rules/30436106), "Protect main", read back from GitHub after it was applied:

| Setting | Effective value |
| --- | --- |
| Enforcement and target | Active, on `refs/heads/main` only |
| Pull request required | Yes, with 0 approvals |
| Required checks | `pytest`, `pytest-postgres`, `node-test`, `gitleaks`, accepted only from GitHub Actions (app `15368`) |
| Branch up to date with `main` | Required |
| Open review conversations | Must be resolved |
| Force push, deletion | Blocked |
| Bypass list | Empty. GitHub reports `current_user_can_bypass: never` for the administrator account |

- **Administrators.** They cannot bypass the rules while the ruleset is active. An administrator can still edit or disable it, and every agent uses that one account. Only a separate identity with fewer rights closes this gap. Changing the ruleset needs the founder's approval each time.
- **A GitHub default.** GitHub also turned on `require_extra_approval_for_unattributed_changes`. It concerns Copilot pull requests and has no effect while 0 approvals are required.
- **Not tested by force.** No push or merge to `main` was attempted, because a successful one would deploy. The configuration was read back instead.
- **Merge order.** Each merge to `main` puts every other pull request behind it, and updating a branch changes its head. [#334](https://github.com/herauralite/trading-platform/pull/334) contains #326 and #328. Merging those first would change the head that was reviewed.

## Why

Before this, `main` had no branch protection or ruleset, and it deploys to production. "Exact-head CI and independent review" was written policy that GitHub did not enforce. The last twelve merged pull requests have no GitHub review.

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

The December 23 audit rates this high (F-03) and asks for it before any merge.

Add `pytest-postgres-18` once [#328](https://github.com/herauralite/trading-platform/pull/328) is on `main`. Required earlier, it would block every branch that lacks it.

Do **not** require `contracts`, `isolated-browser` or the `disposable` checks yet. They run only when certain paths change, so a pull request that does not touch those paths would wait forever. Three of the draft Guardian workflows in [#330](https://github.com/herauralite/trading-platform/pull/330) also share the name `disposable`, so GitHub cannot tell them apart. Until each has a unique name and reports on every pull request, the reviewer confirms them by hand.

## Order

1. **Done, one collaborator:** everything above except approvals.
2. **Add a reviewer identity:** a second person, or a separate account for an agent that did not write the change. It needs write access for its approval to count. Do not share its credentials with the authoring agent.
3. **Then:** turn on the approval rules.

Until step 3, the reviewer posts a comment with the exact SHA reviewed, the checks seen, and any findings. That is a record, not enforcement.

## Step 1 as a file

Applied exactly as below. App `15368` is GitHub Actions, so no other app can report these checks. Check names verified on `main` on December 24.

```json
{
  "name": "Protect main",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [],
  "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "pull_request", "parameters": {
      "required_approving_review_count": 0,
      "dismiss_stale_reviews_on_push": true,
      "require_code_owner_review": false,
      "require_last_push_approval": false,
      "required_review_thread_resolution": true}},
    {"type": "required_status_checks", "parameters": {
      "strict_required_status_checks_policy": true,
      "required_status_checks": [
        {"context": "pytest", "integration_id": 15368},
        {"context": "pytest-postgres", "integration_id": 15368},
        {"context": "node-test", "integration_id": 15368},
        {"context": "gitleaks", "integration_id": 15368}]}}
  ]
}
```

At step 3, set `required_approving_review_count` to `1` and `require_last_push_approval` to `true`.

## Check it works

Use a throwaway branch and never merge it:

- A direct push to `main` is refused.
- A pull request with a failing required check cannot be merged.
- After step 3, the author cannot approve, and a new commit removes an earlier approval.

## Rollback

Set the ruleset to *Disabled* in Settings → Rules. No code or deployment changes. For an urgent production fix, prefer Railway or Vercel rollback to the last good deployment, which does not need a merge. If the owner must bypass, record the reason, SHA and follow-up review in the release issue.
