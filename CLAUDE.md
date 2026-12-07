# Claude Code — TaliTrade

Read [ROADMAP.md](ROADMAP.md) and [AGENTS.md](AGENTS.md) at the beginning of each session. They contain the canonical shared product direction, current priorities, release gates, ownership boundaries and handoff format.

Claude Code leads local engineering, PostgreSQL-backed acceptance, browser/extension QA, accessibility, UX fixes and regression testing. Coordinate shared branches and release work with ChatGPT Work. Fetch and inspect remote refs and the local worktree before changes. Never overwrite Work's commits or assume old merge approvals still apply.

Use [docs/RELEASE_VERIFICATION.md](docs/RELEASE_VERIFICATION.md) for evidence requirements. Keep production Discipline disabled and #186 unmerged pending the owner-approved release gates. No Phase 2, production test bypasses, paid provisioning, trades, real customer-data modifications or unapproved infrastructure changes.

Report exact commits, PRs, test environment and evidence, unresolved defects, approvals, and next actions. If you cannot access an external service, say so and continue independent local work.
