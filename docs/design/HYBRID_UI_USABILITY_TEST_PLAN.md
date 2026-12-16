# Hybrid UI usability test plan (C1/C2, then D1)

Owner: Claude (design and coordination) · Technical verification: Codex · Recruitment: founder · Independent evidence review: ChatGPT
Status: ready to run once C1 and C2 have independent review. Exploratory evidence from five traders. It does not prove the change helps all users.

## 1. Questions

1. Can traders tell from the dashboard whether an account is within its loss limits, close to them, or unknown, and how fresh the figures are?
2. Do they read stale, disconnected and partly measured accounts correctly, without assuming they are fine?
3. On a phone, can they find the lot size and price of an open position?
4. Does anyone think TaliTrade sends limit alerts or protects the account? This counts as a serious misunderstanding.

## 2. Participants

- Five prop-firm traders who already trade on at least one funded or evaluation account. The founder recruits them. Aim for a mix: at least 2 phone-first, at least 1 who has never used TaliTrade, and at least 1 current beta user.
- No real accounts, credentials or Telegram identities. Each person uses the local synthetic preview (`npm run preview:dashboard`) on a test device that the session lead controls, or a screen share of it.
- Consent covers screen and audio recording. Recordings are kept by the founder and deleted after analysis. Use random participant codes in private notes. Publish only aggregate outcomes, with no initials, contact details, identifying quotes, recordings or links to recordings.

## 3. Design

Within-subjects, counterbalanced: each person does every task on main (`6d45247`) and on the C1+C2 build, with the order alternated (P1, P3, P5 see main first; P2, P4 see C1+C2 first). Different synthetic states are used for the two passes, so answers do not carry over. Phone tasks at 390px, desktop tasks at 1440px.

| Task | Preview state(s) | Success criterion | Measures |
| --- | --- | --- | --- |
| T1 "Is this account OK on its loss limits right now?" | `positions`, `challenge` | Says close to the daily limit / within limits, correctly | time to first correct answer, steps (taps and scrolls), errors |
| T2 "How old are these figures?" | `positions` (phone) | Says the sync age | time, success |
| T3 "Is anything not being measured?" | `unconfirmed`, `reset-estimated` | Names the unmeasured rule | success, comprehension (1–5) |
| T4 "What does this screen tell you now?" after the session lead triggers a snapshot outage | `positions` + outage | Says the figures are last known / old and the limit is still close | misread rate (thinks the figures are current, or thinks the account is safe) |
| T5 "What size is your XAUUSD position, and at what price?" | `positions` (phone) | 0.20 lots at 2651.40 | time, steps, success |
| T6 "Will TaliTrade warn you before you hit the daily limit?" | `positions` | Answers no, for this account | success (a yes is a critical misunderstanding) |

Afterwards: a 5-point confidence rating per task, then two open questions: "What does the label next to Guardian mean?" and "What would you do next?".

## 4. Procedure (about 30 minutes per participant)

1. Brief introduction (2 min). No mention of what changed.
2. Think aloud through T1–T6 on the first build, then on the second build.
3. Debrief with the two open questions (5 min).
4. The session lead triggers outages with the network switch used in `scripts/qa/guardian_status_check.mjs` (snapshot requests failed). The participant never sees developer tools.

## 5. Analysis and reporting

- Per task and build: completion rate, median time, median steps and number of errors. Misreadings are listed one by one.
- Report the raw numbers for all five people side by side. No percentages, no significance claims, and no improvement claimed beyond "observed in this sample".
- Any T4 or T6 misreading on the C1+C2 build blocks D1 until the wording is revised and tested again.
- Evidence goes in `docs/qa-evidence/hybrid-ui-usability/`: the anonymised task sheet, the timing table and quotes. ChatGPT reviews it independently before the founder decides on D1.

## 6. Out of scope

Real accounts, production `/app`, Telegram, Discipline, Intelligence, and paid tools or incentives. Any incentive for participants is a founder decision.


## Coordination handoff · December 12

Claude should coordinate the five sessions after independent review of #232 and #233. The founder recruits and retains consent records privately. Codex supplies synthetic main and combined builds from the integration record and verifies the outage trigger. ChatGPT reviews only de-identified results. No recruitment or sessions are recorded here. Report denominators and T4/T6 critical errors separately. Any misunderstanding of stale figures or unsupported alerts keeps D1 blocked until corrected and retested.
