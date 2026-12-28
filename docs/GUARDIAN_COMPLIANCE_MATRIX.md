# Guardian compliance: evidence matrix

December 24, 2026. Hardening on top of the frozen candidate [#334](https://github.com/herauralite/trading-platform/pull/334) at `bfa68da390222fbf38b87bb2a4818179ac642bd1`, which is unchanged. The provider's message is kept privately. Nothing here enables a feature.

## Protective execution

| Condition | Enforced by | Tests |
|---|---|---|
| Evaluation and Master accounts only | The approval record **and** the trader's saved setup must both name the same covered program. Missing, unfinished, trial, other-firm or unknown setups are refused. Checked at review, at consent, on each check and before each change | `test_only_a_finished_covered_program_counts`, `test_saved_program_must_equal_the_approved_program`, `test_ineligible_setup_cannot_be_reviewed_armed_or_reach_the_broker`, `test_setup_changed_during_a_watch_stops_it_before_any_change` |
| Competition accounts excluded | Record must say `false` explicitly. Unknown broker names and competition labels are refused | `test_broker_identity_fails_closed`, `test_fundingpips_excludes_competition_and_unverified_programs` |
| No entries, pending orders, take-profit changes or partial closes | One module can write to the provider. The last step before sending allows only a single stop price or a full close with no options. It now checks the body as well as the address | `test_network_boundary_refuses_everything_outside_the_pilot`, `test_only_one_module_can_write_to_the_provider` |
| Stops only tighten | Unchanged | `test_tighten_only_and_verify_on_new_read`, `test_no_write_without_approval_checks_and_no_widening` |
| Opt-in for each account, pause and revocation | Unchanged | `test_owner_can_stop_after_sync_loss`, `test_scoped_firm_review_revoked_before_dispatch` |
| Automated actions and stops logged | Every stop records its cause, including when a request is still unconfirmed or the log itself failed | `test_every_stop_records_its_own_cause`, `test_uncertain_action_keeps_the_real_cause`, `test_a_reason_lost_to_a_failed_journal_write_is_recorded_at_review` |
| Approval, halt, consent and revocation changes logged | [Control record](GUARDIAN_AUDIT_POLICY.md) | `test_control_changes_are_recorded_once_per_change`, `test_consent_can_be_matched_to_the_recorded_approval_without_private_values`, `test_entry_consent_changes_and_revocation_are_recorded` |
| Retention and export | [Policy](GUARDIAN_AUDIT_POLICY.md), proposed | `test_application_never_rewrites_audit_history`, `test_export_is_owned_bounded_complete_and_read_only`, `test_export_reports_what_is_missing` |
| All firm program rules still apply | **Not automated.** Needs a written check before the pilot | None |

**What the eligibility check cannot prove.** Match-Trader reports only DEMO or REAL, not the program. The saved setup is the trader's own statement. A competition account with an ordinary broker name, saved as an Evaluation, would still depend on the operator checking the login with the firm.

## Browser entry protection

**Off, and it cannot be switched on by the existing flag and allowlist alone.** FundingPips has not answered whether browser entry pauses are allowed.

- A separate operator record is now required, with `browser_entry_pauses` set to `true`. The execution approval never counts. Test: `test_execution_approval_never_becomes_entry_permission`.
- Competition labels, unknown brokers, REAL accounts, expired or mismatched records are refused. Tests: `test_entry_guard_needs_its_own_complete_clearance`, `test_entry_guard_rejects_unsupported_identities_even_with_a_matching_record`.
- If the saved program differs from the record, entries stay paused and the trader's cap is kept. Test: `test_entry_guard_pauses_when_the_saved_program_differs`.
- E8 keeps its own permission, limits and code path. No E8 approval exists.

## Read-only monitoring, assessed separately

No code changed. Production already does this.

| Case | Against the approval | Position |
|---|---|---|
| Evaluation and Master accounts, trader's own token | Account, Portfolio and Market data access are covered | Within scope |
| Monthly Competition accounts | Excluded. The approval does not separate reading from trading | **Treat as not authorized. Ask the provider** |
| Trial or practice accounts | Not mentioned | **Ask the provider** |
| The browser extension reading account pages | Not mentioned | **Ask the provider** |
| Other firms | Not covered | Each needs its own review |

Linking an account does not ask for or check the program, so a competition account can be synced today. The software cannot recognize one reliably. Recommended once the provider answers: ask for the program when linking, refuse declared competition accounts, and review existing links without deleting history.

## Approved but not built

These are later roadmap items. The pilot stays at stop tightening. Each needs its own design, tests, independent review and founder approval.

1. Take-profit placement and changes.
2. Partial closes.
3. Cancelling the trader's own pending orders.
4. Daily time cutoffs.

Full closes, the loss buffer and profit giveback already exist and stay outside the first pilot.
