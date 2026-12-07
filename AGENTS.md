# TaliTrade agent instructions

Start every engineering, QA, security, deployment or product-planning session by reading [ROADMAP.md](ROADMAP.md). It is the shared product plan, active priority list, role assignment, release policy and handoff contract. Read [docs/RELEASE_VERIFICATION.md](docs/RELEASE_VERIFICATION.md) for evidence requirements. Read the actual code and current GitHub refs before making changes.

The older [TALITRADE_CONTEXT.md](TALITRADE_CONTEXT.md) is historical background; its old deployment/authentication/credential assumptions are not current instructions. Current production uses Railway PostgreSQL. Do not copy credentials or use stale auth bypasses.

- Preserve the Guardian, Discipline, Intelligence sequence and existing Phase 1 scope.
- Production Discipline and public release are NO-GO until required gates pass and the owner approves. Keep #186 unmerged and the production feature flag unset; no global enablement or Phase 2.
- Coordinate PR ownership with Claude Code (local engineering/QA) and ChatGPT Work (independent review, infrastructure, production verification). Fetch latest refs; never overwrite another session's work.
- Use isolated synthetic QA only; no production test authentication bypasses, real trades, artificial XP on customer accounts, sensitive data exposure, paid provisioning or payments.
- Verify exact-head CI and distinguish local/fixture/staging results from real production acceptance. Test actual transport recovery; do not require SSE if none exists.
- Keep historical Neon revocation INCONCLUSIVE until provider evidence is obtained; don't silently waive gates.
- The owner retains approval for scoped production changes, merges requiring approval, spending and releases.
- End with an evidence-based handoff per ROADMAP.md. Update the roadmap through a scoped documentation PR when objectives or verified status change.

If instructions conflict, use current explicit owner authorization and repository safety requirements; ask only for genuine permission/access dependencies. Verify current state rather than relying on static SHAs in the roadmap.
