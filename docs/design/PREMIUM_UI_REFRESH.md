# Premium UI v1 — isolated source candidate

Founder-selected reference: in-chat preview screenshots IMG_0163 and IMG_0164. The design direction intentionally elevates type and spacing while retaining TaliTrade's navy palette and semantic risk colors. Display values now use proportional system sans-serif and tabular numerals. Exact in-chat font identity has not been established.

This candidate adds a stylesheet to the existing app and a separate stylesheet for the existing landing, privacy and 404 routes. All existing HTML except the four stylesheet links is unchanged. No backend or JavaScript logic is changed. Desktop navigation uses the existing three destinations, styled as a side rail. The separately delivered synthetic founder prototype explores a dedicated Accounts workspace, Guardian summary and new navigation; those features are not implemented in this source candidate.

Base: 6d452476b6665560f38f581fe2f7a7ef9094773a. C1/C2 #232/#233 and documentation #234 remain held and must be reconciled separately; this is not a merge. No D1 or future feature activation. #186 remains unmerged. Production Discipline and public release NO-GO; Neon revocation INCONCLUSIVE.

Actual full repository runtime, integration, exact-head CI, Safari, accessibility, authenticated production appearance and founder visual approval are outstanding. The separate offline prototype passed 28 Chromium viewport/route checks and tested synthetic interactions only.

Vercel has been observed automatically deploying draft-branch commits, including documentation. Do not update a ref, open a PR or deploy this object under the current no-deployment restriction. A later separately authorized scoped design PR and roadmap documentation PR should record approved baseline, dependencies and test evidence. No production changes.
