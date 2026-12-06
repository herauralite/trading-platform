# Owner decision sheet: privacy, Terms, support and deletion (6 Dec 2026)

One place for every open `[[DECISION]]` / `[[LEGAL]]` marker in this PR's documents. Each row gives the
engineering **recommended default** where the code supports one. **A default is not legal advice.** Rows marked
**Legal** need a qualified lawyer. Nothing here is published; `/privacy` and the absence of `/terms` are unchanged.

**Production database:** PostgreSQL on Railway (Railway private network). Earlier drafts referred to Neon, which is a historical host; whether any Neon project still holds copies of user data is an owner fact to confirm (F1).

How to use: write the decision in the last column, then the marker is replaced in the draft in one follow-up commit.
The drafts must not be published while any marker remains.

## A. Identity and versioning (both documents)

| # | Marker | Where | Recommended default | Decision |
|---|---|---|---|---|
| A1 | Legal entity name, form and address | Privacy "Who is responsible"; Terms §1 | None possible: no entity is recorded anywhere in the repo. **Blocks publication.** | |
| A2 | Version and effective date | Privacy header; Terms header | **Proposed (founder, Dec 6): version 1.0**, effective on the day the page is published (not the approval date) | |
| A3 | How changes are announced | Privacy "Changes"; Terms §15 | In-app notice on next sign-in plus a Telegram bot message for material changes; new version and date on the page | |

## B. Privacy policy

| # | Marker | Recommended default | Decision |
|---|---|---|---|
| B1 | Rankings paragraph (B-P1) | Public board is contained (#215, merged). Rankings #216 is disabled in production: **omit the paragraph** until #216 is approved; then use the text in `docs/RANKINGS_PRIVACY.md` §4 | |
| B2 | Hosting regions and transfer safeguards (Railway API and PostgreSQL, Vercel, Cloudflare) | Owner reads the region from each dashboard; list them. Safeguard wording is **Legal** (e.g. SCCs) | |
| B3 | Google Fonts / favicon service | **Self-host fonts and icons before public release** (removes a third party); keep and disclose for the closed beta | |
| B4 | Backup and log retention | Owner reads the **Railway PostgreSQL** backup configuration (whether backups are enabled, their schedule and how long they are kept) and the Railway, Vercel and Cloudflare log retention from the plans in use; state those numbers, nothing longer. No figure is assumed here | |
| B5 | Response time for privacy requests | Publish no number of our own; the internal target is D2. Whether a statutory maximum must be stated is **Legal** | |
| B6 | Legal rights wording (GDPR/UK/US) | **Legal** | |

## C. Terms of Service (`docs/legal/TERMS_OF_SERVICE_DRAFT.md`; details in `TERMS_OWNER_QUESTIONNAIRE.md`)

| # | Marker | Recommended default | Decision |
|---|---|---|---|
| C1 | Minimum age, excluded countries | **Proposed (founder, Dec 6): 18+.** Country exclusions **Legal** | |
| C2 | Affiliations with firms or brokers | Confirm none, as the draft says | |
| C3 | Regulatory status | **Legal**. Draft already says: no advice, no execution, no recommendations | |
| C4 | §6a Discipline clause | **Leave out** while Discipline is off in production | |
| C5 | Firm permission for third-party tools | Users remain responsible for their firm's terms (as drafted); owner confirms no firm has objected | |
| C6 | Notice before changing or ending features | 30 days for discontinuing the Service; none for individual features | |
| C7 | Fees | **Proposed (founder, Dec 6): free during the beta.** Suggested wording: "Free during the beta; we will give notice before any charge" | |
| C8 | Data after termination | Same as the privacy policy (B4) and the deletion design | |
| C9 | Limitation of liability | **Legal**. Do not publish placeholder wording | |
| C10 | Governing law, venue, disputes | **Legal**, follows A1 | |
| C11 | Do Terms apply to the closed beta at all (B-L2)? | **Proposed (founder, Dec 6): approved Terms and privacy disclosures are in place before the closed beta starts.** Content still needs **Legal** | |

## D. Support (blocker B-S1)

| # | Decision | Recommended default | Decision |
|---|---|---|---|
| D1 | Support channel and who reads it | **Proposed (founder, Dec 6): the existing mailbox `support@talitrade.com`.** Still to name: one responder plus one backup | |
| D2 | Internal response expectation | **Proposed (founder, Dec 6): first response within two working days** (internal target, not published) | |
| D3 | Where reports are tracked | Private issue list or spreadsheet without personal data beyond the request id | |

Runbook: `SUPPORT_RUNBOOK.md`.

## E. Account deletion (blocker B-D1; `ACCOUNT_DELETION_DESIGN.md` §7)

| # | Decision | Recommended default | Decision |
|---|---|---|---|
| E1 | Approve the Phase 1 process | **Proposed (founder, Dec 6): verified, support-handled deletion** (ownership verified through the bot; no deletion on email alone) | |
| E2 | Authorise writing the deletion script (§5) | Approve writing and local testing only; production runs need approval per request | |
| E3 | Deletion record: keep, how long, legal basis | Keep request id, salted hash, date, outcome; retention **Legal** | |
| E4 | Stated timescale | None stated until D1/D2 are in place (see B5) | |
| E5 | Phase 2 self-service and grace period | Not for launch | |

## F. Infrastructure facts the owner must supply

| # | Fact | Why |
|---|---|---|
| F1 | Whether any historical Neon project still exists and holds user data | If yes: delete it, or list Neon as a processor and state its retention |
| F2 | Railway PostgreSQL backup settings and retention | B4, deletion scope text |
| F3 | Hosting regions (Railway, Vercel, Cloudflare) | B2 |

Not supplied by engineering: the legal entity (A1), any retention period, and any regulatory conclusion.

## G. Already settled (for reference)

* Public leaderboard contained (#215, a193f9e). Close B-P1 after production deployment of a193f9e or later is verified.
* Rankings founder decisions (#216 `docs/RANKINGS.md` §8); production stays disabled.
* Discipline stays off in production; #186 and #214 are held for the separate rollout.
