# Pace: state-driven character proposal (documentation only)

**Status: proposal.** Discipline is release-restricted (#186 held; production flag unset; no Phase 2). Nothing
here is implemented, and nothing should be until the owner authorises it. The Pace that exists today lives in
Challenges (`tali-challenges.js`): a CSS-built turtle with a wardrobe, walk/bob/blink/nod/skip loops and a
reduced-motion guard. This proposal changes nothing in Challenges.

## What Pace should feel like

Patient, warm and unhurried. Pace celebrates **preparation, learning, reflection and rest**, never trading activity,
P&L, position size or frequency. A no-trade day is a complete, valid day: Pace treats it as such.

## States and their only legitimate triggers

| State | Shown when (real routine state only) | Motion idea | Never |
|---|---|---|---|
| Idle | Routine page open, nothing in progress | Slow breathing (scale 1→1.015, 4 s), blink every 6–8 s | Loops while off-screen |
| Preparing | Morning preparation in progress (form focused or partly saved) | Looks at a small checklist, head tilt | Implied urgency |
| Learning | Today's lesson open | Reading pose, page turn on next question | Reacting to correctness with disappointment |
| Thinking | Waiting for a saved response (in-flight request) | Head tilt, single "…" | A success pose before the server confirms |
| Encouraging | A step saved (confirmed by the API) | Nod on the Discipline curve (`--m-ease-discipline`), 600 ms | Counting trades or P&L |
| Resting | Rest/observation day chosen | Shell-tuck, slow breathing | Guilt or "missed" cues |
| Reflecting | Evening reflection open | Looks toward a horizon line, sunset tint | Grading the day by outcome |
| Routine completed | All chosen steps saved for today | One-off celebration: 900–1200 ms, restrained particles (≤ 12 leaves/sparkles), then back to Idle | Replays on reload or poll; XP or rewards |

Rules:
- Every transition is driven by the routine's real state. Triggers come from API-confirmed saves, never from optimistic UI.
- Reduced motion swaps each state for a static pose and the same text label.
- A text equivalent is always present. Pace is `aria-hidden`, and the state is announced in words.

## Implementation options

| Option | Pros | Cons | Fit |
|---|---|---|---|
| **Rive state machine** (`.riv` + runtime ~150 KB wasm/JS) | Real state machine, blend between states, small asset files, designer-friendly rigging | New runtime dependency and asset pipeline; WebGL/canvas accessibility is opaque; needs a designer; Telegram WebView performance unverified | Best long-term if Pace becomes a central brand character |
| **Lottie** (JSON + player ~60 KB) | Mature, After Effects pipeline | No native state machine; transitions between clips are manual; JSON can be heavy | Weaker: Pace needs states, not clips |
| **SVG + CSS/WAAPI rig** (current approach, extended) | Zero dependencies, accessible DOM, matches existing Pace, honours the motion tokens and reduced-motion contract | Hand-built rig; complex blends get laborious | **Recommended first step**: a state machine in ~200 lines with parts (shell, head, eyes, legs) animated by WAAPI |

Recommendation:
1. Prototype the SVG/WAAPI rig in an isolated page with synthetic states, together with the `TaliMotion.play` keyed-animation pattern, so a state change cancels the previous pose.
2. Measure idle cost: it must pause when off-screen (IntersectionObserver) and in hidden tabs.
3. Decide on Rive only if a designer-made rig is commissioned. That is a spending and dependency decision for the owner.

## Prerequisites before any implementation

- Owner authorisation for Discipline work beyond Phase 1, or a decision to scope Pace to Challenges only.
- #200 and #208 merged (they edit `tali-challenges.js`).
- An illustration direction for Pace. The current CSS turtle versus a commissioned rig is the owner's choice.
