# Adaptive Workspace — ChatGPT development prototype (2026-12-13)

This standalone offline HTML implements the first interactive slice of the founder-selected original hybrid UI direction (project sources Types of UI.txt and TaliTrade_Original_Hybrid_UI_Proposal.md). It preserves the approved Premium navy/proportional typography, while changing the information architecture: Home, Accounts, Guardian, Activity and Review.

- Fixed Home priority slot driven by sample rule/freshness states; never treat stale/unknown as healthy.
- Unified account cards/table and filters; per-currency totals exclude stale, disconnected and incomplete fixtures. Equity minus balance is explicitly a difference, not a realized P&L metric.
- Account-specific rule details and truthful API limit-alert disclosure.
- Separate open/pending/closed activity, mobile rows retain size and prices, sample Review filters recompute metrics from loaded closed-trade rows.
- Offline state lab: critical, stale, disconnected, unknown, empty, recovery; no credentials, API traffic, customer data, trades or feature activation.
- Discipline and Intelligence are nonfunctional future concepts, not releases. Existing production Challenges, profile/settings, authentication and provider connection flow still need parity integration.

Source: adaptive-workspace.html (verified Git blob 3ecca1db7662d1bdde052988bd8b282e86886ae8). Local Chromium test: five widths 360/390/834/1180/1440 × five screens (25 layout checks) and five interaction suites (account card/table filters, account selection, activity, filtered review, outage, same-account recovery, empty/reset). Zero page errors or HTTP requests. Layout checks verify document width and presence; not comprehensive a11y or actual Safari/iPad acceptance. Synthetic fixtures, not production runtime or authenticated backend QA.

This PR is design development only, stored outside the served frontend. Do not publish it as a hosted app, merge/deploy or activate features. Premium V1 #239 is a separate held release. Preserve C1/C2 and integrated RC evidence; reconcile existing contracts and tests before integrating with actual app. ChatGPT owns the design implementation. No broader backend changes or new releases authorized.
