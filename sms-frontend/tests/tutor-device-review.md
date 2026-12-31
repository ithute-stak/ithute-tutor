# Tutor device and accessibility review

This is the outstanding manual portion of the v1 checklist in draft PR #116. No result is recorded by this document. Each four-point group stays at zero until its full evidence is available. Keep the CI, critical blocker and release requirements in #116 unchanged.

Start with the [compact operator checklist and offline evidence packet](device-operator.md). Use the detailed cases below for every applicable variation.

## Set up an isolated review

- Record the exact build SHA, date, time zone, device model, OS and browser versions, screen reader and input method. Match the revision to both passing CI runs. Review the real devices separately from Playwright and automated Orca output.
- Use only a disposable, network-isolated HTTPS test system with synthetic accounts and no live integrations. Do not use a real school, external identity service, delivery provider or production backup. Leave Community and financial activity off. Use a clean browser profile with sync disabled.
- Prepare two schools with distinct invented names and overlapping room names. Include one administrator who can switch schools, a second administrator with the same role in the first school and a learner without administrative access. Use the opt-ins and fixture cases in `rooms-api.cjs` for the review school only. Confirm restricted data is absent at the other school.
- Use a separate tab for sign-out or account changes and a separate test administrator for permission changes. Bound each scenario to five minutes. Stop and mark it blocked if the setup or expected state cannot be verified. Run one scenario at a time. Reset synthetic state between cases.

## Physical browser restoration (4 points)

Repeat each row on Android Chrome and iPhone Safari. With an unsaved booking or an open stay register, test each return path separately. Switch apps and resume, restore after the OS discards the browser process, and navigate away and back with browser history. Record whether the page resumed from memory or loaded again. An ordinary reload cannot demonstrate a cached return.

| While away | Required observation on return |
| --- | --- |
| Keep the same session | A still-mounted draft and its focus survive revalidation. Record any loss after OS discard separately. Do not claim draft restoration from a fresh page without observing it. |
| Disconnect during the identity check | Private content stays hidden. Retry receives focus, repeated failures remain covered and reconnecting restores only the authorized workspace. |
| Expire the synthetic session, then repeat with explicit logout | Sign-in is required. There is no private flash, usable stale form, or silent submission. |
| Switch to another school, then repeat with a learner and with a different administrator in the same school | Only the active identity's records, school choices and personal preferences appear. Old drafts, errors and pending saves do not cross the switch. |
| Revoke the active role or a secondary membership | The restricted view closes or the revoked choice disappears. An unchanged active scope keeps its draft. Repeat with a visible tab during revocation. |
| Remove a parent link while a leave draft is open | With two enrolled children, remove the selected child, then repeat for an unselected child and a reserved place. Confirm the old dialog and revoked child disappear before the page becomes usable, the remaining learner is accessible, and no draft is saved. Repeat during a pending records fetch and after an offline retry. |

Check the isolated request and audit records for unintended writes after every change. Record the first visible frame and the focused control on return. Treat a private flash, a foreign write, a still-usable revoked action or a lost audit event as a release blocker.

## Human accessibility review (4 points)

Use a hardware keyboard and then VoiceOver on iPhone and TalkBack on Android. Record actual spoken feedback and focus order for every row. Compare results with the automated scans for this SHA. Check light and dark modes, enlarged text, narrow layouts and the on-screen keyboard.

| Workflow | Actions and observations |
| --- | --- |
| Rooms | Open and close the dialog, trigger invalid time and an overlap, then correct to an adjacent interval. Hear the problem, reach the field and confirm a single booking. Interrupt the save reply. Verify focus reaches Check calendar and the draft stays locked until the same school, staff account and day are confirmed. Confirm the review does not send a second save. Repeat with a room edit and scheduling rules, interrupting the first refresh too. Check the warning about discarding the draft, focus on Retry and the final review prompt, then compare the stored revision with the audit event. Skip a lesson, reserve its slot, try to restore it, cancel the reservation and restore again. Interrupt replies and the first calendar read. Verify focus on Check calendar, Retry and the current schedule message, with no repeated write. Move a recurring lesson to another date and interrupt the response. Repeat with a competing edit. Check that a stale destination leaves only Retry, that View moved lesson opens the verified date and that the newer revision survives. |
| Booking revisions | Reschedule an ordinary booking, lose the response and have a second administrator move it to a third day between calendar reads. Verify that inconsistent results expose only Retry. Check focus, spoken date and time for the actual booking after retry. Try to cancel an outdated revision and verify the newer one is shown without another write. Repeat with permission loss and confirm neither date nor any stale controls appear. Compare the two actors and event order in the audit history. |
| Attendance | Open the absence list, toggle the filter, inspect monthly detail and repeat after a failed session check. Confirm the reader announces the updated list size or empty result, including a day with no absences. Verify the filter keeps focus and its state on return. An account change must never reveal a previous report. In a teacher correction window, check that the status control and Correct button announce the learner. Interrupt a save reply and its first recovery read. Verify focus on Check register, one save, the correct mark and one matching audit entry. Repeat with a lesson mark and verify unchanged daily totals. Withdraw permission in a separate administrator session while the teacher is editing. Check that the stale change is refused and the saved mark remains visible. |
| Report cards | In a synthetic school with report review enabled and automatic reminders off, confirm a current report by keyboard and check focus and speech. Repeat with a replaced report, a removed link and a different guardian in the same school. Check that a stale open, download or confirmation never marks either copy as received. With two synthetic guardians of one learner, drop the confirmation reply and fail the first status read. Verify the keyboard reaches Check receipt status, the outcome is announced and retry issues only a read. The second guardian must remain unconfirmed. Repeat for an uncommitted submission and verify fresh confirmation requires an explicit action. Switch to the other guardian while a confirmation or status read is pending. An old response must never announce success for the new account. Release an approved report without published marks. Check that the learner can download only their current version and cannot see or confirm guardian activity. Remove a sibling link while opening the family portal or statement. Verify the remaining learner stays available and the removed learner’s data never appears. |
| Family PDFs | With two linked learners and two guardians, change account, learner or access while a test PDF is pending. Check no obsolete file opens or downloads. Confirm an authorized copy works and an unavailable one gives accessible feedback. Do not enter payment workflows. Verify a synthetic unpaid invoice is unavailable until the school opts in and unavailable after withdrawal. Check both policy changes in the audit and verify balances are unchanged. |
| Parent leave | Interrupt a successful leave submission and the following history read. Check that focus moves to Check my requests, the warning is announced, and Enter reads history without submitting again. Switch siblings and verify private reasons stay with the correct learner. Confirm withdrawal feedback and a single request and withdrawal in the audit. |
| Learner and guardian restoration | Suspend Results and a guardian leave draft. Retry offline and then reconnect. An unchanged enrolment retains the draft. Repeat after a class move with the same links and after ending a placement. Check for a single frame of stale results, old draft or actionable download, then confirm the new class or access error. Verify access to authorized history separately. |
| Class changes | With a fresh synthetic learner, move to another class. Change the seat count and assign a teacher. Interrupt each save reply and its first verification read. Check the retry is named, visible and keyboard accessible. Confirm that retry only reads, the result is announced, one event per change is saved and older attendance remains in the original class. Repeat after a role change and verify no stale write. |
| Admissions | Review missing evidence and eligibility feedback. Resolve it with synthetic inputs, then verify the decision is announced and stale approval cannot apply twice. Interrupt a placement reply and its first status read. Check keyboard focus on Reload application, the announced result, the class and start date, and exactly one saved seat. Check stale invitation feedback in a second tab without copying or sharing the setup link. |
| Hostel | Navigate occupancy by room, attempt a conflicting allocation, then check out a test stay. Verify feedback, refreshed counts and return focus. |

Confirm each control has an understandable name and state. Focus must be visible, unobscured, confined to an open modal and returned sensibly on dismissal. Check contrast over the actual backgrounds. Record any clipped content, inaccessible error, unexpected focus loss or keyboard trap. A scan with no serious or critical findings is required alongside the human results.

## Additional checks for admissions and attendance

On both devices, switch between two staff accounts with the same school and role before an assisted submission and during an intake or register save. Repeat with permission withdrawn. Verify the previous draft and any incoming reference disappear. Review the saved settings and audit actor in a fresh authorized session. An unconfirmed write must never be sent automatically on return.

Start with monthly downloads disabled. Verify that no button appears. Enable the download option alone and confirm the file contains only learner names with admission numbers and recorded totals. Enable daily detail separately and check an approved absence, an unmarked day and a date outside enrolment. The absence filter does not restrict the full monthly download. Confirm the screen reader explains the scope and announces the outcome.

Change an approved leave decision in a second test tab without changing the download policy. Try to export the first tab's outdated report. Verify the file is withheld and focus returns to the current figures. Repeat with a correction while the file is being generated.

Withdraw download access while the file is being prepared. No file should be offered after revalidation fails. Verify focus returns to the refreshed report with an explanation. Distinguish an audit event for generation from evidence of an actual download. Use an isolated profile with no cloud storage or spreadsheet sync and discard downloaded fixtures after the review.

## Interrupted admissions review

Use a disposable school and two synthetic reviewers. Open a flagged application with verified evidence, enter a note, and acknowledge eligibility. Interrupt the identity or school check before approval reaches the API. Repeat with touch, a hardware keyboard and the platform screen reader.

- With the original account, confirm the session message and retry action are announced. Check Tab, Shift+Tab and Escape while disconnected. The underlying review must stay concealed and intact. Restore connectivity and retry the session check. Confirm focus returns to Approve, the draft and acknowledgement survive, and no decision is sent. Approve explicitly and check for exactly one decision and one matching reviewer event.
- Repeat separately with expiry, another reviewer with identical permissions, a different school and withdrawn access. The private draft must never reappear, even for a frame. Verify zero decisions and zero decision events for those attempts.
- On each device, repeat separately after app suspension with the page still mounted, after actual OS discard and restoration, and after browser history return. Never count a fresh load as a successful mounted recovery. Record whether the browser resumed or reloaded. Distinguish physical keyboard navigation from swipe navigation. Check timetable fields, booking cancellation recovery and the leave reason in both themes for visible focus, readable contrast and speech. Browser simulations cannot close these checks.

## Evidence for the draft

Record one row per scenario, return path and device. Use pass, fail or blocked. Leave unobserved results unverified. Include only sanitized test observations, never cookies, credentials or personal records.

| SHA and CI runs | Date and device details | Scenario and input | Expected and observed behavior, including focus and speech | Audit result | Outcome and outstanding issue |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

Retest affected cases after changes. Dispose of the test profile and isolated fixtures at the end of the review. These checks authorize no release.
