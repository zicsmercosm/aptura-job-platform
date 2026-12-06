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
