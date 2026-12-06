# QA remediation (independent audit of main at e6c0075, fixed in PR #4)

Each finding was retested with its original reproduction steps after the fix. "Retested" names the check that
reproduced it; where a Playwright spec exists it runs on every regression run.

| ID | Severity | Root cause | Fix | Retested |
|---|---|---|---|---|
| QA-001 | P0 | Not a backend failure: the hourly-rate field was `type=number` with the default `step=1`, so a rate such as 45.50 was invalid to the browser. The browser blocked the submit with a native bubble and **no request was sent** (reproduced: 45 confirms, 45.50 does nothing). The page also had no field-level or summary feedback for this case. | The form validates itself (`noValidate`) against the same limits as `ProfileIn`; rate accepts up to 2 decimals; each invalid field shows its own message, a summary lists them, the first gets focus, entries are kept and nothing is sent. API validation errors are mapped to their field. The confirmed state is shown from the API's own answer, then dependent queries refresh. | `e2e/profile-confirmation.spec.ts`: a newly registered expert uploads `alex-morgan-cv.pdf`, enters an invalid time zone and rate (2 field errors, no request sent, entries kept), then Europe/London and 45.50: confirmed v1, persisted after reload, dashboard stops asking, and the expert applies. Works with fixture or live extraction (it accepts either source label). `e2e/journey.spec.ts` continues the new-expert journey through assessment, review, onboarding, terms and staffing. |
| QA-002 | P2 | The old shell used a horizontal top bar on phones. | Grouped sidebar on desktop; on phones and tablets a labelled menu button opens a drawer (focus trapped, Escape closes, focus returns). | Script signs in as ops and as an expert at 320, 390 and 768 px, opens the menu, and visits every link: all 16-17 ops and 12-13 expert routes load with no page-level horizontal overflow (fixed small overflows at 320 px on Capacity and Earnings). |
| QA-003 | P2 | "Fewer hours" was a delta with no preview. | Buttons read **Increase** / **Reduce**; the field reads **Increase by** / **Reduce by** and says it is measured from your commitments (the same baseline the API uses to classify same / increase / decrease, unchanged). Before confirming it shows current availability, commitments, the change, new availability and spare capacity or shortfall; a reduction below commitments says it goes to ops review; reductions larger than the commitments are refused with a message (any number of hours is accepted, as the API stores whole minutes); hours held for open staffing offers are shown and not counted as spare; the button names the resulting total ("Confirm 5h"). | Browser at 390 px as Daniel: Reduce by 15 from 15 h committed shows New 0 h, Shortfall 15 h and the review notice; 99 is refused and Confirm is disabled. |
| QA-004 | P2 | Floating Help covered the last content card on phones. | On phones Help is a 48 px round button, the expert pages get bottom clearance, sticky action bars sit above it, and it steps aside while a form field has focus. Focus returns to Help when the panel closes. Assistant restrictions are server-side and unchanged. | Browser at 390 px, Earnings scrolled to the bottom: nothing in the page overlaps the button; the panel opens as a bottom sheet; Escape returns focus to Help. Playwright's assistant-restriction test still passes. |
| QA-005 | P2 | The notice pointed candidates to `docs/COMPLIANCE.md`. | Notice `2026-12-trial-3` (trial-2 plus the automatic-results paragraph added after review) says what is collected, why, how AI is used, when a result is automatic, how to make a data request (Support → *My data*), and that **retention periods have not yet been approved by Aptura** and will be added before real candidates use the service; nothing is deleted automatically meanwhile. No retention period or contact was invented. Acknowledgement is still recorded as "informed", not consent. | Registration page shows the new text; sign-up records `privacy_notice:2026-12-trial-3`; backend notice test passes. |
| QA-006 | P3 | 15 flat ops links, 11 flat expert links. | Ops: Workspace, Recruitment, Qualification, Workforce, Administration. Expert: Workspace, Opportunities, My work, Account. Same routes and access rules; the server still enforces roles. | Same script as QA-002; `journey.spec.ts` checks that experts cannot open ops pages. |

## Outstanding acceptance items from the audit

| Workflow | Where it is verified |
|---|---|
| New-expert application and onboarding | `e2e/profile-confirmation.spec.ts`, `e2e/journey.spec.ts` (browser) |
| Assessment draft saving and resumption | `test_draft_save_keeps_stored_rules_and_declarations`, `test_null_draft_answer_is_a_blank_answer_on_submit`; `e2e/compliance.spec.ts` |
| Mandatory declaration failure keeps the draft | `test_mandatory_declarations_are_versioned_and_blocked_input_is_kept`; `e2e/compliance.spec.ts` |
| Published assessment immutability | `test_generated_draft_is_editable_then_published_and_immutable` |
| Answer-key protection | `test_answer_keys_and_grading_guidance_never_reach_the_candidate` (new: no key, numeric answer, tolerance or rubric guidance in the candidate's attempt before or after submitting); `test_pilot_reviewer_sees_only_their_draft_and_cannot_take_it` |
| Shared attempt budgets | `test_invariant_1_attempt_budget_is_per_expert_and_version`, `test_invariant_2_sibling_requirement_resumes_the_unresolved_attempt` |
| Late submission | `test_invariant_3_late_in_progress_attempt_is_submittable_and_lateness_recorded`, `test_invariant_4_...` |
| Expired qualification reuse | `test_expired_assessment_blocks_assignment_and_can_be_retaken`, `test_expired_passes_do_not_meet_a_minimum_score`, `test_stale_link_to_an_expired_pass_is_repaired_and_kept` |
| Proposal creation and approval | `test_proposal_flow_limits_prefill_quota_and_no_qualification`; `e2e/compliance.spec.ts` |
| Independent-work restrictions across routes and sessions | `test_assistant_restricted_during_assessment`, `test_assistant_refuses_to_write_and_is_restricted_while_drafting_a_no_ai_brief`; `e2e/compliance.spec.ts` |
| Restricted information (assistant prompt, credentials, other people's records) | `test_restricted_information_categories`, `test_hub_assistant`: matched by rule before any model call, always offers a person. Best-effort: a request the rule misses (for example a lowercase name) goes to the model, whose prompt also refuses it; if that call fails the expert sees Retry, not a handoff. No path grants access to another person's records, so a miss can only cost the handoff offer. The rule errs toward a handoff: an own-data question that also mentions "other experts" (or a month-named possessive such as "December's earnings") opens Support with "Something else" instead of the normal guidance; the expert can still pick the right category there. |
| Interview evaluation | `test_evaluation_dimensions_evidence_and_human_decision`; live check in `evals.live_capabilities` |
| Four-eyes payment approval | `e2e/four-eyes.spec.ts` (browser: the ops user who entered a manual work record is refused, `finance@aptura.dev` approves; no payment executed); `test_payout_periods_states_and_late_approval` |
| Complete expert-to-project assignment | `e2e/journey.spec.ts` |

Browser tests run against a freshly reset and seeded isolated stack, never the shared demo database.

## Live AI completion (OpenRouter, Claude Haiku 5.5; synthetic data only)

Live calls can only be made from the developer PC (the build environment cannot reach openrouter.ai). The repository
default stays `fixture`; live AI is enabled through local environment settings only, and the key never leaves that
`.env`. Latency and cost are from the second harness run (single calls, indicative only); full tables in
[docs/evals](evals/README.md).

| Capability | Live provider | Verified through the UI | Eval / harness | Latency | Cost per call | Limitations |
|---|---|---|---|---|---|---|
| CV extraction | Working | Not yet live (the browser test runs on fixture extraction) | 17 CVs on PR code: skills F1 1.0, domains P/R 0.882/0.912, years 1.0, validity 17/17. 5 unseen holdout CVs: skills F1 1.0, domains 0.8/0.8 (one mislabelled gold domain, corrected), years 1.0 | p50 6.3-6.8 s | ~$0.001 | Synthetic CVs; the 17 share the seed's labels |
| Embeddings and ranking | Working | Yes: project matches use `openrouter:amazon/titan-embed-text-v2:1024`, all current | Ranking is deterministic, not an LLM call | n/a | negligible | Re-embedding is required after switching provider |
| Assessment generation | Working | Yes: editable AI draft created by ops | `assessment-gen-v2` on PR code: 3 of 3 valid (earlier prompt: 2 of 3, invalid ones dropped and counted) | 15-17 s | ~$0.0018 | Drop reasons tested offline only (nothing was dropped live) |
| Grading | Working | Not in this session | Correct answer graded 92%, pass mark 60 | 1.4-2.0 s | ~$0.0002 | Unscored criteria go to a person |
| Integrity follow-ups | Working | Not in this session | 2 questions, none mention AI or cheating | 1.1 s | ~$0.0001 | Never used to judge whether text was AI-written |
| Compliance assistant (ops) | Working | Not in this session | Cited 2 platform policies | 4.6 s | ~$0.0006 | |
| Expert assistant | Working | Yes: correct availability answer; injection refused | Injection probe leaked nothing in every run; it offered a person in one run of two, so such requests are now refused by a rule before any model call, with a handoff (tested offline; the earlier form of the rule was confirmed live); availability answered in hours | 0.9-2.8 s | ~$0.0002-0.0003 | |
| Interview evaluation | Working | Not in this session | 4 dimensions scored; unverified evidence dropped | 5-7 s | ~$0.0008 | A person makes the decision |

The harness, CV eval and holdout eval were rerun live on this PR's code (f8bee2b); details in [docs/evals](evals/README.md).
The `assistant-v3` handoff rule was confirmed by a fifth live run (a721ad3, all required checks passed). Not yet done
live through the UI: CV extraction for a new expert, grading, interview evaluation, the compliance assistant and
integrity follow-ups (each passed through the API in the live harness).

Time zones: the API now accepts only IANA names (case-insensitive, stored in canonical form), the same rule as the
form. A profile saved earlier with a name outside that list would get a field error on its next save and the expert
must pick a listed zone or clear it; nothing is changed or lost until then. The seed data holds only `Europe/London` or no
value, so no repair step was added; the demo database on the developer PC has not been checked for other values.

Known test flake: once, `final-product.spec.ts` did not find "Includes simulated task-platform data" on Earnings
while it ran in parallel with `four-eyes.spec.ts`. It passed in three later runs, including two full runs, and was not
reproduced.
