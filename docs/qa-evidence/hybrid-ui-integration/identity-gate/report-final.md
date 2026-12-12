# Visual identity gate: PENDING

Baseline main 6d45247 (provisional) · candidate projected final: #232 9e80ba6 + dcc428c, #233 db690ae with the last-known dimming removed (local 1d02eb3)
Chrome/158.0.8127.107, DPR 1, en-US, America/Los_Angeles, reduced motion. Fonts: @fontsource/inter 5.3.2, @fontsource/jetbrains-mono 5.3.1 (hashes in report.json; Same files on both sides. Not verified to be byte-identical to the files Google Fonts serves to production.)

16 distinct deviations: 0 unlisted, 16 listed but not approved.

| Capture | State | Changed pixels | Height | Painted face (figure) |
| --- | --- | ---: | --- | --- |
| fresh-390 | current data, daily loss near its limit | 17.735% | 2249→2400 | JetBrains Mono SemiBold (web font) |
| fresh-834 | current data, daily loss near its limit | 10.049% | 1856→1916 | JetBrains Mono SemiBold (web font) |
| fresh-1440 | current data, daily loss near its limit | 12.33% | 1206→1266 | JetBrains Mono SemiBold (web font) |
| healthy-390 | current data, within limits | 18.043% | 2023→2185 | JetBrains Mono SemiBold (web font) |
| healthy-834 | current data, within limits | 10.599% | 1604→1664 | JetBrains Mono SemiBold (web font) |
| healthy-1440 | current data, within limits | 12.259% | 1059→1119 | JetBrains Mono SemiBold (web font) |
| unknown-390 | rules not confirmed | 18.379% | 1933→2095 | — |
| unknown-834 | rules not confirmed | 10.347% | 1610→1670 | — |
| unknown-1440 | rules not confirmed | 11.182% | 1110→1170 | — |
| empty-390 | no account connected | 0% | 844→844 | — |
| empty-834 | no account connected | 0% | 1112→1112 | — |
| empty-1440 | no account connected | 0% | 900→900 | — |
| analytics-390 | Analytics page | 0.041% | 4041→4041 | — |
| analytics-834 | Analytics page | 0% | 2888→2888 | — |
| analytics-1440 | Analytics page | 0% | 2888→2888 | — |
| delayed-390 | summary 14 minutes old | 18.24% | 2380→2568 | JetBrains Mono SemiBold (web font) |
| delayed-834 | summary 14 minutes old | 10.581% | 1976→2055 | JetBrains Mono SemiBold (web font) |
| delayed-1440 | summary 14 minutes old | 12.829% | 1326→1406 | JetBrains Mono SemiBold (web font) |
| critical-390 | daily loss past the limit (server status) | 16.771% | 2249→2375 | JetBrains Mono SemiBold (web font) |
| critical-834 | daily loss past the limit (server status) | 10.051% | 1856→1916 | JetBrains Mono SemiBold (web font) |
| critical-1440 | daily loss past the limit (server status) | 12.333% | 1206→1266 | JetBrains Mono SemiBold (web font) |
| disconnected-390 | broker needs re-authorisation | 19.046% | 2350→2555 | JetBrains Mono SemiBold (web font) |
| disconnected-834 | broker needs re-authorisation | 11.557% | 1928→2025 | JetBrains Mono SemiBold (web font) |
| disconnected-1440 | broker needs re-authorisation | 13.225% | 1278→1358 | JetBrains Mono SemiBold (web font) |
| outage-390 | snapshot requests failing | 18.984% | 2249→2437 | JetBrains Mono SemiBold (web font) |
| outage-834 | snapshot requests failing | 11.202% | 1856→1935 | JetBrains Mono SemiBold (web font) |
| outage-1440 | snapshot requests failing | 13.975% | 1206→1286 | JetBrains Mono SemiBold (web font) |
| recovered-390 | outage, then a successful refresh without reload | 17.735% | 2249→2400 | JetBrains Mono SemiBold (web font) |
| recovered-834 | outage, then a successful refresh without reload | 10.049% | 1856→1916 | JetBrains Mono SemiBold (web font) |
| recovered-1440 | outage, then a successful refresh without reload | 12.321% | 1206→1266 | JetBrains Mono SemiBold (web font) |

## Deviations

- **pending** new-component `div.guardian-summary.meter-explain` look: ∅ → background-color: rgba(0, 0, 0, 0); background-image: none; border-top-width: 0px; border-top-style: none; border-top-color: rgb(232, 244, 253); border-radius: 0px; box-shadow: none; opacity: 1; filter: none; stroke: none; stroke-width: 1px; fill: rgb(0, 0, 0) · exception C2-summary (functional) · fresh-390, fresh-834, fresh-1440, healthy-390, healthy-834, healthy-1440, unknown-390, unknown-834, unknown-1440, delayed-390, delayed-834, delayed-1440, critical-390, critical-834, critical-1440, disconnected-390, disconnected-834, disconnected-1440, outage-390, outage-834, outage-1440, recovered-390, recovered-834, recovered-1440
- **pending** new-component `h3.challenge-sub.meter-q` look: ∅ → font-family: Inter, sans-serif; font-size: 13px; font-weight: 600; font-style: normal; color: rgb(163, 192, 212); letter-spacing: 0.2px; text-transform: none; text-decoration-line: none; background-color: rgba(0, 0, 0, 0); background-image: none; border-top-width: 0px; border-top-style: no · exception C2-subsection (functional) · fresh-390, fresh-834, fresh-1440, healthy-390, healthy-834, healthy-1440, unknown-390, unknown-834, unknown-1440, delayed-390, delayed-834, delayed-1440, critical-390, critical-834, critical-1440, disconnected-390, disconnected-834, disconnected-1440, outage-390, outage-834, outage-1440, recovered-390, recovered-834, recovered-1440
- **pending** layout `thead < table.dash-table` display: table-header-group → block; position: static → absolute · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `tr < table.dash-table` display: table-row → flex; padding-top: 0px → 9px; padding-bottom: 0px → 9px; gap: normal → 3px 10px; flex-wrap: nowrap → wrap · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** new-component `tr < table.dash-table::after` look: ∅ → background-color: rgba(0, 0, 0, 0); background-image: none; border-top-width: 0px; border-top-style: none; border-top-color: rgb(232, 244, 253); border-radius: 0px; box-shadow: none; opacity: 1; filter: none; stroke: none; stroke-width: 1px; fill: rgb(0, 0, 0) · exception C1-row-break (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `td < table.dash-table` display: table-cell → block; padding-top: 9px → 0px; padding-right: 8px → 0px; padding-bottom: 9px → 0px; order: 0 → 1 · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `td < table.dash-table` display: table-cell → block; padding-top: 9px → 0px; padding-right: 8px → 0px; padding-bottom: 9px → 0px; order: 0 → 4 · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** look `td.dt-num.opt` font-size: 13px → 12.5px · exception C1-revealed-cells (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `td.dt-num.opt` display: table-cell → block; padding-top: 9px → 0px; padding-right: 8px → 0px; padding-bottom: 9px → 0px; padding-left: 8px → 0px; order: 0 → 4 · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** new-component `td.dt-num.opt::before` look: ∅ → font-family: Inter, sans-serif; font-size: 12px; font-weight: 600; font-style: normal; color: rgb(163, 192, 212); letter-spacing: normal; text-transform: none; text-decoration-line: none; background-color: rgba(0, 0, 0, 0); background-image: none; border-top-width: 0px; border-top-style: n · exception C1-labels (accessibility) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `td.dt-neg.dt-num` display: table-cell → block; padding-top: 9px → 0px; padding-bottom: 9px → 0px; padding-left: 8px → 0px; order: 0 → 2 · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `td.dt-num` display: table-cell → block; padding-top: 9px → 0px; padding-bottom: 9px → 0px; padding-left: 8px → 0px; order: 0 → 2 · exception C1-phone-rows (layout) · fresh-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** layout `td.dt-num.dt-pos` display: table-cell → block; padding-top: 9px → 0px; padding-bottom: 9px → 0px; padding-left: 8px → 0px; order: 0 → 2 · exception C1-phone-rows (layout) · fresh-390, healthy-390, unknown-390, delayed-390, critical-390, disconnected-390, outage-390, recovered-390
- **pending** new-component `section.card.challenge.is-last-known` look: ∅ → background-color: rgb(30, 44, 58); background-image: none; border-top-width: 1px; border-top-style: solid; border-top-color: rgba(255, 255, 255, 0.05); border-radius: 12px; box-shadow: none; opacity: 1; filter: none; stroke: none; stroke-width: 1px; fill: rgb(0, 0, 0) · exception C2-last-known-class (functional) · delayed-390, delayed-834, delayed-1440, disconnected-390, disconnected-834, disconnected-1440, outage-390, outage-834, outage-1440
- **pending** look `span.tb-status` color: rgb(77, 205, 138) → rgb(239, 118, 118); border-top-color: rgb(77, 205, 138) → rgb(239, 118, 118) · exception C2-outage-red (accessibility) · outage-390, outage-834, outage-1440
- **pending** look `span.tb-status::before` background-color: rgb(77, 205, 138) → rgb(239, 118, 118); border-top-color: rgb(77, 205, 138) → rgb(239, 118, 118) · exception C2-outage-red (accessibility) · outage-390, outage-834, outage-1440
