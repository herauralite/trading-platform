# GitHub Support request — sensitive data removal (ready to send, not sent)

Contains no secret values. Send from the repository owner's account at
https://support.github.com/contact → "Removing sensitive data". Re-checked 2026-12-03.

**Before sending:** fill in the bracketed line in "Credential status" with what is actually true at that moment.
Do not say the database credential is revoked until the owner has confirmed it in the Neon console
(see `STABILIZATION_CLOSEOUT_2026-12.md`, owner action O1).

---

**Subject:** Sensitive data removal: purge pull-request references and cached views for herauralite/trading-platform

Hello,

A credentials file (`backend/.env`) was committed to my public repository **herauralite/trading-platform**.
On 2026-11-26 I removed it from every branch with `git filter-repo --sensitive-data-removal` and force-pushed
the rewritten history (557 commits rewritten; first changed commit
`bd81bafefa935df678893a67eaeaa6962dcbba83` → `61dd55f1145a955f19a92feba135f24459563652`).
A fresh clone of all branches has no commit touching `backend/.env`. There are no forks, no tags and no
other collaborators.

The old commits are still publicly reachable because closed pull requests keep `refs/pull/<n>/head`
pointing at pre-rewrite history. As of 2026-12-03 these commits, all of which add, change or delete
`backend/.env`, still return HTTP 200 on github.com and the REST API:

- `4658918bc7b32e8115813011d12c7e580478bd14`
- `225821b6d032625d8245cbec9a25edc985a7181d`
- `185a98229d2b86be7258129b97263692d7818e4b`
- `e1ed682df3cc1399ec7a11a763e1c42e83a9ff8f`
- `a88818d7648ffa1f434ea79f8a1586ee631ebf40`
- `f41b4de10728f58471b45399c5ca7d9f869fd1aa`
- `bd81bafefa935df678893a67eaeaa6962dcbba83`

(`58cb5e201fd818634b012a05d6de4adc88eb8e59` already returns 404.)

**Affected closed pull requests (136)** — each `refs/pull/<n>/head` contains at least one commit above:

1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 13, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 30, 31,
32, 33, 34, 36, 37, 39, 41, 43, 45, 47, 49, 51, 53, 55, 57, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68,
69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94,
95, 96, 97, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115,
116, 117, 118, 119, 120, 121, 122, 124, 125, 126, 127, 128, 129, 130, 131, 132, 133, 134, 135, 137,
139, 140, 142, 143, 144, 146, 147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159

**Credential status:** the Telegram bot token in that file has been revoked and replaced; the application
secret and database URLs in that file are no longer used by the application.
[The database role in that file: "has been deleted / its password reset on <date>" — OR — "is being revoked".]

Please:
1. Remove the pull-request references listed above (or point them at rewritten history) and garbage-collect
   the unreachable pre-rewrite objects.
2. Purge cached views of the commits listed above, including commit, diff, blob and raw views of `backend/.env`.
3. Confirm when this is done.

I accept that the diffs of the listed closed pull requests may change or become unavailable.

Thank you.

---

## Verification afterwards (read-only)

```bash
for s in 4658918bc7b32e8115813011d12c7e580478bd14 225821b6d032625d8245cbec9a25edc985a7181d \
         185a98229d2b86be7258129b97263692d7818e4b e1ed682df3cc1399ec7a11a763e1c42e83a9ff8f \
         a88818d7648ffa1f434ea79f8a1586ee631ebf40 f41b4de10728f58471b45399c5ca7d9f869fd1aa \
         bd81bafefa935df678893a67eaeaa6962dcbba83; do
  curl -s -o /dev/null -w "$s %{http_code}\n" "https://github.com/herauralite/trading-platform/commit/$s"
done   # every line must end in 404
```

Then, in a fresh clone: `git fetch origin '+refs/pull/*/head:refs/prs/*'` and
`git log --all --oneline -- backend/.env` must print nothing.

Even after GitHub purges, anyone who cloned or cached the repository before 2026-11-26 may still hold the old
file. That is why revoking every credential in it is required regardless of the purge.
