# Assessment invariants

These four rules from PR #2 must hold after any change to assessments. `backend/tests/test_invariants.py` tests each one.

1. **Attempt budget per expert and version.** An expert has a fixed number of attempts for one assessment version, for
   life. Starting from another application, membership or device does not create new attempts; only an audited ops grant
   adds one.
2. **Sibling resume.** If the expert already has an unresolved attempt for the same version (for example from another
   job that uses the same assessment), starting the sibling requirement resumes it instead of spending a second attempt.
3. **Late submissions are accepted and marked.** An attempt submitted after its deadline is still submitted and graded;
   the audit entry records it as late so a person can decide.
4. **A requirement is not failed while its final attempt is still in progress**, even after the time limit. Viewing
   the application, applying to a sibling job or starting again leaves the step pending; it resolves on submission.

Also keep: approving a proposal never awards a qualification (ADR 0008), and no integrity signal changes an outcome
without a person (ADR 0007).

## Interview qualification rules (PR #5)

Tested in `backend/tests/test_interview_library.py` (test names in brackets).

5. **Published interview versions never change**, and a session keeps the version it started on even after a new
   version is published (`test_versions_are_immutable_and_new_versions_do_not_change_sessions`).
6. **A pass is a reusable qualification for that exact version.** Publishing a new version changes nothing by itself.
   Moving a job or project to it is an explicit transition with a reason and an audit entry; with `apply_to_open`, open
   applications go back to their steps (never rejected), and the older pass stays in history and still counts wherever
   the older version is required. Repeating a transition adds nothing (`test_qualification_reuse_version_change_and_audited_transition`).
   Reverting the owner doesn't undo that opt-in; ops withdraw a transition-added step on an open record with a reason
   and an audit entry, keeping the row and every pass (`test_round17_withdraw_a_transition_requirement_after_reverting_the_version`).
7. **Every required interview must be passed before assignment**; the 409 names each missing one in `blocked_by`
   (`test_multiple_required_interviews_block_assignment_until_passed`).
8. **The deadline is the server's.** Reconnecting does not reset it; extensions and voids are ops actions with a reason
   and an audit entry (`test_timed_interview_server_deadline_reconnect_adjustment_and_void`). Past the deadline and grace
   period the attempt is finalised with its saved answers by any read or review, ops' own detail and decision included,
   and it no longer restricts the assistant (`test_round17_closed_timed_interview_is_ready_for_review_without_a_list_visit`).
9. **Attempts are per expert and version** for catalogue starts and ops invitations alike, and concurrent starts create
   one session (`test_catalogue_visibility_eligibility_and_concurrent_starts`, `test_ops_invite_names_the_exact_version_and_respects_attempts`).
10. **Adaptive follow-ups stay inside the version's competencies**, are stored with the session, and never decide an
    outcome (`test_adaptive_followups_are_constrained_and_persisted`).

## Live AI interviews (experimental)

Tested in `backend/tests/test_live_interview_api.py` and `backend/tests/test_live_interviews.py`.

11. **Live is a format of the same interview**, not a separate qualification: same immutable version, attempts, pass
    reuse and human decision; the written timed format is always available before the call starts
    (`test_transcript_becomes_answers_evaluation_sees_it_and_a_person_decides_a_reusable_pass`,
    `test_written_alternative_uses_the_same_version_and_blocks_the_live_call`).
12. **One private room per attempt, joinable only by its expert**, with a short-lived, room-scoped, non-owner token;
    rejoining never moves the deadline (`test_room_and_tokens_are_private_rejoin_keeps_the_deadline_and_other_accounts_are_refused`).
13. **The server deadline ends the call**: speech after it is not saved, the room closes and the attempt is finalised
    for review (`test_server_deadline_finalises_closes_the_room_and_refuses_rejoin`).
14. **A technical failure is never a fail**: it is flagged for ops, who can void it with a reason
    (`test_technical_failure_is_flagged_never_failed_and_ops_can_void_it`).
15. **Only what was said is scored**: the evaluation gets a speaker-attributed transcript and must not score voice,
    accent, appearance, eye contact, personality or emotion; no camera frame reaches the agent
    (`test_live_evaluation_payload_is_speaker_attributed_and_forbids_non_content_scoring`).
16. **The interviewer model cannot award, decide or move deadlines**: the server-side Director picks every step and only
    follow-up wording comes from the model (`test_live_interviews.py`).
17. **Off unless configured**: disabled by default, and missing keys disable it without breaking startup
    (`test_live_format_is_off_by_default_and_missing_keys_only_disable_it`).

## Project scope (PR #6)

Tested in `backend/tests/test_project_scope.py`, `test_compliance_workspace.py`, `test_staffing_interest.py` and
`test_ranking.py` (test names in brackets). See [PROJECT_SCOPE.md](PROJECT_SCOPE.md).

18. **Project access comes only from active assignments**, checked on every request; ops with none see empty lists,
    and revocation applies to the next request (`test_lists_show_assigned_projects_only_and_admin_sees_all`,
    `test_revocation_takes_effect_on_the_next_request_and_is_audited`).
19. **The server resolves each record's project**; ids from other projects are 404, and the scope header never widens
    access (`test_direct_ids_and_mutations_on_other_projects_are_not_found`,
    `test_scope_header_is_validated_and_never_widens_access`).
20. **Platform tasks need a delegated permission**, and payouts stay behind `finance.manage` independently of project
    access (`test_platform_tasks_need_a_delegated_permission`).
21. **A multi-project expert's other projects show only as aggregate hours**
    (`test_multi_project_expert_record_hides_other_projects`).
22. **The assistant's project comes from the scope, not the message**, and it cannot publish
    (`test_assistant_uses_the_selected_project_and_cant_be_redirected`, `test_assistant_recommends_but_cannot_publish`).
23. **Platform safeguards can't be weakened; published policy versions never change**, and approving a template or a
    custom request needs a second person (`test_ordinary_ops_cant_change_platform_rules_or_use_unapproved_options`,
    `test_project_ops_publish_from_approved_templates_with_impact_and_history`,
    `test_template_approval_needs_a_second_person`, `test_custom_requests_including_ai_drafts_need_review_before_use`).
24. **Spare capacity is never assumed**: confirmed only when the expert confirmed their total, offers never exceed
    global capacity, and currencies are never added together
    (`test_member_with_20_committed_confirms_40_and_offers_20`,
    `test_offers_never_exceed_global_capacity_and_acceptance_reduces_demand`,
    `test_one_expert_several_requests_one_notification_and_separate_currencies`).
25. **Ranking weights change order, never eligibility guards**; unknown features lower coverage, not fit
    (`test_presets_and_custom_weights_change_order_not_guards`, `test_default_ranking_guards_and_unknowns`).

Also keep: an AI-drafted job description cannot be published until a person marks it reviewed, and an AI interview
draft is only ever a draft (`backend/tests/test_ai_drafts.py`).
