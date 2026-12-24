# School isolation rollout

Each school uses its existing schools.id. Central accounts, schools, subjects, grades, classes and the public research workflow are shared. School access comes from an active school_memberships row for an active school. Platform administrators use a signed platform claim or the configured bootstrap subject. The school selector accepts X-School-ID or the workspace cookie. A session binds to one validated school.

## Staging

1. Restore a backup to a dedicated staging database. Use a migration owner for schema changes and a separate login with NOSUPERUSER, NOBYPASSRLS, NOCREATEDB and NOCREATEROLE for the API. Give the login no inherited owner or elevated privileges.
2. Set DATABASE_URL to the runtime connection, TUTOR_MIGRATION_DATABASE_URL to the schema owner connection, and TUTOR_RUNTIME_ROLE to the runtime login. The entrypoint grants privileges for a dedicated Tutor database. Keep other applications in separate databases. Mount private_receipts on persistent storage outside public web roots.
3. Stop old API workers before migrating. Run the backend entrypoint once with the command true and confirm the Alembic head. Start the matching API and desktop releases together. The API rejects authenticated school access using a superuser or BYPASSRLS login.
4. Check historical memberships, especially former students and staff. Reconcile legacy payments, attendance and mobile transactions with missing school ownership from source records. Keep ambiguous records out of school views. Migrate legacy public receipt files only after validating payment ownership. Remove old public web server mappings.
5. Test the platform directory at /platform, the school selector and /dashboard/access. Verify changes appear in the audit trail. Check suspension, reactivation, stale edits, and transfer release, claim, review and acceptance. Confirm previous school funds remain private. Verify real authentication, push and provider callbacks separately before enabling live operations.

## Recovery

Keep a tested pre-release backup and the previous image tags. On a failed rollout, stop application writes, preserve logs and reconcile any newer records before restoring the staging-tested snapshot and matching application versions. Downgrades deliberately retain access history and payment ownership. An older API has no school transaction context and cannot safely serve the protected schema.

## School services and daily registers

Before upgrading, run the following query using the migration owner with access to all schools. Reconcile any duplicates against the original register before proceeding. The new unique index fails on conflicts and never discards records.

```sql
SELECT school_id, student_id, attendance_date, count(*)
FROM student_attendance
WHERE school_id IS NOT NULL
GROUP BY school_id, student_id, attendance_date
HAVING count(*) > 1;
```

- In /platform, select a school and open Manage. Core retains school administration, admissions, enrolment and academics. Complete adds reports, operations and learning. Custom enables individual groups. Existing schools default to Complete without an expiry. The end date is inclusive in the school time zone. Packages do not charge money. Active membership and private receipt byte counts are operational measures, not login activity or total disk usage.
- To appoint an administrator, verify the central account ID and email independently. The account must already be linked to Tutor. For an existing member, use Staff access in the school. No invitation emails are sent.
- In /dashboard/setup, select the year, terms and classes. Subjects are shared across classes of the same grade within that school. New links default to one daily and five weekly credit hours. Check the school profile, time zone and curriculum before scheduling. Support tickets and replies stay in the application.
- In /dashboard/students/attendance, assign a teacher to a class and subject, then verify the register as that teacher. The register shows current placements valid on the chosen day. Attendance requires an open term. Verify moves before attendance and test a full class. Test assessment creation, score entry, publication and locking on a disposable school.

## Calendar, results and accounts

1. In Academics, activate the correct term. Timetables are filtered by term. Test a room conflict and removal. A closed term blocks further attendance and results. Before closing a term or year, review the register and publish and lock assessments. Closure is final in the desktop interface.
2. Use Results to reload saved scores, mark absences and download reports. Locking requires a score, absence or excusal for each current class member. Report means use published, scored work and exclude absences and excusals. Test a linked parent and an unrelated account.
3. In Payments, review the school currency and billing dates. Configure one fee plan per grade. Annual billing sums all four amounts. Monthly billing requires twelve months and divides each quarter into three instalments, assigning any remaining cents to the earliest months. The last day of each instalment is its due date. Plan changes apply to future invoices. Existing overlaps block automatic reissue.
4. Confirm payment evidence before recording a payment. Use a unique reference per school for fees and per employee for payroll. Both fee routes allocate oldest outstanding invoices first. Extra funds become credit and are applied on future billing. Receipts are immutable. Reconcile legacy unallocated payments and credits before enabling entry. Keep private receipt storage persistent and backed up with the database. No payment provider is called.
5. Select Payroll, review the employee number and configure salary amounts and approved rates. Deductions use the combined configured percentages of gross pay rounded to cents. This is a configurable calculation, with no automatic statutory rate tables or filing. Generating the same employee month returns the original payroll record. Payments apply to the oldest unpaid periods. Check the payslip and reconcile the payment records before release.
6. Test with a cashier, payroll officer and accountant in two schools. Verify school-specific PDFs cannot be fetched from the other school. Verify the learner and linked-parent dashboard uses only the selected school's fees, attendance and published reports. Confirm local policies on live staging data before enabling these features.

## Family access, mobile school and learning

1. Apply tutor20261225_family as the migration owner while old workers are stopped. Verify forced row security on parent_students and tutor_practice. The migration assigns an existing link only when the active family membership and current active enrolment agree and the learner has no other school history. Reconcile unresolved links with the migration owner. They have no school ID and remain hidden. Recovery requires restoring the backup.
2. As school admin open /dashboard/access. Verify the adult’s authority, central account ID and matching email before linking an existing Tutor account. Check each sibling separately. Removing a link preserves membership and any other verified children. Suspend membership separately when offboarding. Test report access after unlinking and after switching schools.
3. Deploy the matching Flutter web build under /research/ on the same origin as /api/ and the desktop site. Keep /research/ available for the survey. Test /research/?view=school with the configured central sign-in callback, school selection, account logout and a PDF download on a phone. Mobile administration and family views are read-only. Learners can submit text answers on mobile. Desktop supports editing and submissions.
4. Enable Learning. Assign a teacher to an active class and subject. Publish a lesson and assignment, submit as an enrolled learner and mark as that teacher. Check the linked family view. For online assessments, add questions totalling the maximum mark, open the quiz, complete marking and only then publish and lock. Keep graded items separate from practice.
5. Add an independent question under Tutor. Practice accepts one response per learner, question and school day. Short answers use normalised matching. Lesson search returns ranked passages from the current class using local TF-IDF retrieval. It does not generate new explanations. Verify an unpublished lesson and another class never appear. Review a generated plan after a wrong answer.
6. Test notices with staff, learners and linked families. Only in-app delivery is provided here. Removing a link does not erase notices already delivered. Use school-wide notices only for non-confidential updates.

## School operations

With Operations enabled, verify a librarian can issue and return a copy, a transport manager can assign and remove a passenger, and a store keeper can reconcile stock with a reason. Check that a stale count is rejected. Verify manager access and that specialist roles see only the registers they manage. Review outstanding loans and passenger lists when a learner transfers.

## Subscription invoices

The current migration head is tutor20270104_offers. No price is assumed. A platform administrator saves the package and enters the agreed service dates, amount in school currency and due date. The school admin can inspect the register. Confirm the intended tenant before issuing. Use one non-overlapping invoice per service period. Void an incorrect open invoice with a reason. Only record full payment after independently verifying settlement and entering its unique reference. Resolved entries are final. This register has no automatic charges, partial settlements, tax calculation, statutory documents or automatic changes to school access. Reconcile outstanding balances and backup restoration before enabling commercial billing.

## Post-restore verification

Restore a consistent database backup to a separate database with the application roles and grants preserved. Set DATABASE_URL to the restored database using the runtime login. From sms_back_end run `python -m scripts.check_school_release`. This read-only check verifies the migration head, runtime privileges, active row security and empty family, practice and subscription queries without a workspace. Compare table counts with the source snapshot, reconcile private receipt files separately and exercise the two-school and identity checks above. Do not route production traffic to the rehearsal database.

## Independent school sign-in

After migration and runtime grants, run the following in the API environment once per new school, using a reviewed, private recipient address and a new restricted output path.

```sh
python -m scripts.provision_local_school ADMIN_EMAIL SCHOOL_NAME learning_center --out PRIVATE_FILE
```

Send the output link privately to that mailbox, then remove the file. Never put the link in logs. The setup link expires in 24 hours and can only set an initial password once. The user must then sign in at /login. The local account has an internal unique user address to avoid taking ownership of an existing central identity. Login uses the invited email. A new sign-in replaces the previous session. Disabling the local account or removing all active memberships prevents access. Research accounts and central platform access remain separate.

## Registration review

Only platform administrators can create schools in Tutor. Keep operator provisioning separate from account sign-in. The additive migration keeps existing verified schools verified and starts other schools in draft. No submission or approval happens during deployment.

1. As the school administrator, open School registration on the dashboard. Save the name, address and phone or email. Supply a registration number or a reference the reviewer can check. Submit for verification.
2. As a separate platform administrator, open /platform, filter Pending review, and choose Manage. Check the submitted details against the issuing authority, give a reason visible to the school, and approve or request corrections. Reload if a decision is stale.
3. Check the result on the school profile. Correct and resubmit when requested. A platform reviewer can withdraw verification with a reason. School access is managed separately. Changes to the name, category, codes or contact details reset pending or verified profiles to draft. Branding changes preserve review status.
4. Confirm the decisions and actor IDs in the school history. Roll back the application pair together if required and retain the review column and audit data.

## Local platform administrators

Use a named administrator with a private, distinct email. On the API host, run
`python -m scripts.provision_local_platform EMAIL NAME --out PRIVATE_PATH`.
If the person also has a local school login, include `--school-email SCHOOL_LOGIN` so Tutor blocks review of that person's own submissions. This records a conflict only. It does not grant either account the other account's permissions. Verify reviewer independence before making decisions.

Deliver the single-use setup URL privately and remove the file. It expires after 24 hours. After setup, use Platform admin at /login. No public platform signup is provided. Platform sessions expire after one hour and a new login replaces the previous session. To revoke access, an operator should set enabled=false and clear session_digest, expires_at, invite_digest and invite_expires for that specific local account. Keep its user ID for audit history.

## One-time platform approval

For an explicitly authorized single-administrator exception, set TUTOR_SINGLE_ADMIN_APPROVAL on the API only to the exact school UUID, pending revision UUID and local platform reviewer UUID separated by colons. Leave unset by default. Never use an email or wildcard. The school must be active and unchanged, the reviewer must be linked to the submitter and Tutor must have exactly one super_admin user. An operator can disable the exception by removing the setting and restarting the API.

The reviewer must acknowledge the conflict and provide a reason in Manage. The decision changes the revision and records single_admin_approval, the original submitter, decision actor and reason in the history. The old grant cannot be reused on resubmission. Remove the spent setting on the next rollout. This is internal Tutor verification only.

## School calendar settings

In Settings, choose New academic year. Enter the school’s year dates, add and name periods in date order, and leave gaps for breaks. Choose a current term only if the school wants to switch immediately. Saving for later leaves the current year and term unchanged. Activate a saved period from Academics. The calendar endpoint accepts one to twenty periods per year and saves all rows together.

The teacher and student term menus show dates for the active school. In New Configuration, staff can copy the saved year’s dates into the billing form. This does not change the teaching calendar or create invoices. Billing frequency remains a separate setting.

## School Configurations

Open /dashboard/settings for the selected school. Overview links to existing school tools. Use #calendar for years and periods, #fees for billing and #rules for attendance, exams, staff leave and report cards. The calendar and fee configuration are saved separately from school rules.

School administrators, principals, vice principals and platform administrators can update rules in their active workspace. The server checks the school and revision, locks the school row, preserves unrelated settings and logs changed fields. A stale editor must reload before saving. Rules are stored under tutor_policy_v1 in schools.settings_json. The profile endpoint cannot replace that key. No migration or automatic initial save is required.

Until configured, all weekdays are available within valid periods, leave has no per-request cap, reports use percentages and the title is Term report. Restrictions apply to new attendance entries, new assessments of type exam and new leave requests. Leave counts both endpoints and includes weekends. A report uses the current scale, title and note whenever generated, even for earlier terms. The scale starts at zero and uses inclusive minimum percentages. Missing scores receive no grade. Existing marks and previously downloaded PDFs are unchanged.

Verify with two school memberships in a test database. Save a distinctive grading scale and weekday selection in one, then switch to the other and verify its rules are unchanged. Confirm an old revision cannot overwrite a later edit. Check a report and PDF at a grade boundary, then verify the unconfigured school still shows percentages only. Do not test by saving example rules in live schools.

### Versioned school rules

In School Configurations → School rules, edit a task and choose Review changes. The comparison covers all the pending changes across grades. Apply immediately or choose a future date. One scheduled revision per school is supported. The server stores the school time zone with the change and resolves the active version on each policy read. Reload an open workspace after the effective date. Cancel a pending change before replacing it. Concurrent edits, cancellations and activation invalidate stale editors.

Change history lists prior saves and schedules. Restore as draft loads the rules in use before the selected change. Discard outstanding edits first. Check any subject and grade references against the current catalogue, then review and save as a new revision. Prior events without snapshots are informational only. The existing access log holds school-scoped snapshots. No backfill, scheduled worker or new table is required.

This versioning covers School rules including grade overrides. Fees, intake settings, term records and PDF artwork retain their own controls. It does not rewrite existing publications. A newly regenerated report uses the currently active rules. Deploy the backend before the web client. Before reverting to an older backend, cancel pending changes and export and convert the updated policy format, as older strict validators will reject the new fields.

### Academic options in School rules

* Promotion is an advisory term result. The rounded mean must reach the school's target and enough reported subjects must reach its pass mark. Missing subject results, missing required categories or too few subjects give Incomplete. No enrolment is moved.
* With category weighting off, each scored assessment retains its individual weight. When enabled, categories must total 100%. Within each category, score/max score is averaged using the individual assessment weights. Zero-weight categories are excluded. A subject without a scored item in every required category has no percentage. The overall mean uses scored subjects only.
* Standard, detailed and summary layouts affect both the results view and PDF. The signature label adds a line for signing. Reports regenerated for past terms use current rules. Saved marks and previously downloaded files remain unchanged.
* Named holiday ranges include both endpoints. The desktop Calendar lists them. By default they prevent new attendance and assessment entries. Schools can independently disable either restriction under Attendance and exams. Existing records, weekday restrictions and recurring timetable slots are unaffected.
* New student registration reserves a globally unique number for 30 minutes using an optional prefix, optional school-local calendar year and 4–10 random digits. The reservation is bound to the school. The default is year plus six digits. Existing identifiers, including transfers, are retained. Legacy direct API clients can supply an unused manual ID only under the default format. If the reservation expires, use Reserve another number before submitting.

### Academic year-end

School admins, principals and vice principals (or the platform administrator in a school workspace) can open /dashboard/year-end from School Configurations or Academic Center. Deployment itself never changes placements or the calendar.

1. Keep the outgoing year active. In Calendar, save the following year with its terms for later. Do not manually close the old year or activate the new one first. The earliest later open year is the destination. Set up its classes and capacities.
2. Review recommendations based on the outgoing final term. Choose the correct next grade for promotion because grades have no fixed ordering. Repeaters stay in the same grade, optionally in another class. Graduation ends only the school's student or prefect membership. Staff choose every decision. Bulk actions replace decisions for the filtered learners in one class.
3. Save a preview. This records the plan in the school audit log without changing placements. An administrator can resume their own latest preview. Explain exceptions and incomplete results, then review the entire roster and available seats, including already allocated places.
4. Finalise from the new year's start through the end of its first term. Lock outstanding assessments and resolve outgoing transfers first. Preview again if information changes. Completion closes the old year and its terms, records graduates, creates continuing placements in the new year and activates its first term in one transaction. It does not duplicate billing, teaching assignments or timetables.
5. Download the year-end PDF register from the confirmation or completed history. Review the new class lists and teaching assignments. There is no single-click undo. Use a disposable school database for rehearsal.

### Admissions and family access

Apply tutor20261230_admissions and grant the application role access to school_intakes and application_evidence. Verify the restricted release check (71 or more protected tables). The migration is additive. Keep intake closed for rollout. Do not drop the new tables when rolling back the containers because they can hold private evidence.

School Configurations → Student admissions opens the register. Each verified school with classes can choose one to four document labels and open Online intake. Share only the generated /apply?school=… link. Staff can also use New application for assisted submissions. The checklist is copied at submission. PDF, PNG and JPEG files up to 2 MB each are stored privately in PostgreSQL. File signatures and size are checked. These checks do not scan for malware or authenticate documents. Review only on a managed device. Staff can reject, replace and verify evidence before approving.

The waiting list is ordered by application date. Approval checks for seats. An administrator reviews waiting applicants when places open. Final enrolment locks the school and classes and rechecks capacity. Automatic placement uses the least populated available class in the requested grade. Existing school transfers remain separate. Enrolment starts on the school-local date and uses matching academic periods when present.

Before enrolling, confirm identity, family authority and email offline. Only a school administrator, principal, vice principal or platform administrator can complete placement. New guardian access uses a single-use 24-hour Tutor setup link displayed for private delivery to the verified guardian. Never place it in review notes. Renew pending guardian link invalidates the previous unused link. Existing activated Tutor family accounts retain their password. No emails are sent automatically. Learner registration creates a school record, not a learner password.

## School password recovery

Apply tutor20261231_recovery before the API rollout. Install scripts/tutor-recovery-relay.py
under /opt/ithute-tutor and both ithute-tutor-recovery unit files under /etc/systemd/system.
Reload systemd and enable the timer with --now. The relay pipes mail directly between
ithute-tutor-api and ithute-mail. Never run the worker with stdout redirected to logs.
Check the unit result and queue age if delivery fails. Disable the timer before rollback.
The additive columns can remain in place when rolling back the API.

The School tab accepts requests for active local school credentials. The public response
is uniform. Requests within five minutes are coalesced and pending mail ages out after
15 minutes. A new delivery replaces the previous link. A successful password change
consumes the 30-minute link and revokes the existing session. Platform, research and
central identities retain their existing flows.

## Admissions by academic year

Apply tutor20270101_intake_year before starting the updated API. A school with exactly
one open calendar inherits that calendar for its existing intake. For multiple calendars,
select the admission year under Admissions → Online intake before accepting applications.
New applications retain the year shown to the family. Older pending applications use the
configured year at approval. Existing enrolments are unchanged.

A future place counts against its target year's capacity. The admission number uses
the year in which that calendar starts if the school includes a year in its format.
The learner joins the active register on the academic year's first day, even when
the first teaching term starts later. The API checks each school's local date at
startup and every minute. A guardian can see the reservation before activation.
The normal family link is created only after activation. Monitor activation errors
in the API logs and investigate any overdue scheduled rows. Keep the migration
in place during rollback and pause admissions until the worker is restored.

### Guardian application tracking

Apply tutor20270102_tracking and grant runtime access before switching the API.
Existing consented online and staff-assisted applications are trackable with their
reference and guardian email at /apply?school=<school UUID>&track=1, including
after intake closes. No messages are queued retrospectively. The trigger records
new submissions and subsequent application status changes within the same transaction.

Keep ithute-tutor-recovery.timer running. Its existing relay prioritises recovery,
then handles up to 25 updates per school per run. Check the service result and
the count of unsent admission_mail rows (sent_at IS NULL) within the selected school.
Relay acceptance does not guarantee inbox delivery. An interruption between
acceptance and commit can cause a retry with the same Message-ID.

### Admission letters

Install the updated scripts/tutor-recovery-relay.py on the host before activating
the new API. The relay accepts messages up to 512 KiB including encoded PDFs.
Apply tutor20270103_letters first. An approval and its PDF commit together for
consented online and staff-assisted applications. Keep admission_mail records
when archiving mail because they hold the original letters. Previous approvals
are not backfilled. The tracking page requires the school, application reference
and guardian email for each download. Reopening or waitlisting withdraws access,
but cannot recall a previously emailed file. A fresh approval issues a new letter.

### Guardian offer response

Apply tutor20270104_offers before switching the API. When approving a consented
application with verified evidence, an administrator must explicitly verify
guardian authority and the email address to enable online responses. Older and
unchecked offers remain staff-assisted. Reopen and approve again after verification
to offer online enrolment. A code requested on the tracker is delivered through
the existing relay and expires after 15 minutes. A successful decision consumes it.
Approval events retain the verifier, response and time. If all classes fill before
acceptance, the school must make a new offer when space becomes available.
Guardian activation links expire after 24 hours. Use the existing invitation
renewal action if necessary. Active guardian accounts keep their credentials.

### Named admission registers

Run the migration through tutor20270112_registers and apply the existing runtime grants before releasing the API, then release the web client. The new admission_registers table uses forced school row-level security. The migration creates no registers and does not modify school_intakes, existing school links, submissions or tracking references.

In Student admissions → Admission registers, a school administrator, principal or vice principal can create, preview and save a register or copy an existing one as a closed draft. Choose the academic year, eligible grades, evidence, extra questions and optional rules. An enabled register is available only during the inclusive school-local window, with a valid school, year and eligible classes. Each open register has its own link. The school link also offers open registers. Online intake still controls the original general application. Close that intake separately when the only available applications should be named ones.

Age is measured on the first day of the academic year. A register limit counts submissions, including rejected applications, and does not reserve seats. Existing placement capacity checks remain separate. Duplicate learner protection still applies across the school. The original identity, contact, consent and evidence controls remain required. The current upload limits are one to four documents of up to 2 MB each. Extra questions allow text, date and single choice with optional help and required flags. Use only questions necessary for admissions.

Each application records its answers, register identity, revision and definition. Later edits do not rewrite these snapshots. Reuse the application search to filter by register name. To pause intake disable the register and retain its definition. Avoid downgrading the migration when registers exist, since that would drop their definitions.

### Applicant portal, interviews and online offers

Apply tutor20270113_applicant and existing runtime grants before deploying the API, mail worker and web client. Keep the existing Tutor recovery mail relay running. The migration adds three forced-RLS tables and the expired and withdrawn statuses. Downgrading drops the applicant tables and is blocked if new terminal statuses exist. Preserve these records and use a forward fix in that case.

Use Student admissions → Applicant settings in each school. Nothing is enabled automatically. Policies apply across that school's general intake and named registers. The usual administrator roles edit policy and the admissions team handles individual applications.

* Email verification lets the guardian see their own consented applications, referrals to tracking and scheduled interviews after the intake closes. Code expiry, attempt limits and a 30-minute session are service safeguards. Verification replaces the previous session for that school and email. This session does not grant guardian account access or replace the separate offer acceptance code.
* Choose a draft retention period in days to enable explicit saves. Only form details and custom answers are saved. Documents and consent must be supplied again. On resuming after a register revision, begin a new application. Existing drafts expire according to their last save. Deleting a draft or submitting it removes that revision. Turning off the portal revokes access sessions. The worker purges expired drafts even while the portal is off.
* Withdrawals, when enabled, apply only before an offer to submitted, under review or waiting list applications. Staff see the withdrawn status. This does not delete the original record.
* Enable interviews and leave the pass mark blank for optional interviews. A numeric threshold, including zero, requires every assigned reviewer to score and the mean to reach the threshold before approval. It applies to pending intake applications. Select active admissions staff, a venue, duration and school-local time. Clash checks cover other pending admission interviews in this school. Rescheduling replaces the previous scores. The mail worker sends the guardian the latest appointment. Panel scores stay out of family responses.
* Offer validity counts elapsed 24-hour periods from a new verified online offer. Blank leaves offers unlimited. Changing the setting does not rewrite existing deadlines. The worker expires unanswered offers and the server checks the deadline again on tracking, letter retrieval, responses and placement. An offer does not reserve a class seat. Staff can filter by expired, reopen for review or review the waiting list in the usual order. No automatic promotion of waiting-list applicants is performed.

Before enabling a school, confirm the mail relay delivers codes, invitations and expiry updates using test mailboxes. Check privacy, withdrawal and retention policies with the school.

### Extended records

Migrate through tutor20270114_records and apply runtime grants before deploying the API and web client. This creates four school-scoped tables with forced row-level security and no backfill. Disable the new features or revert the clients and API before considering a downgrade. Dropping these tables will erase configuration, extended records, links and notes.

School and platform administrators use School Configurations → School records. Select Students, Guardians or Teachers and choose Configure fields. Each school defines labels, types, options, required fields, portal visibility and export permissions. No fields are preselected. Required fields apply on saving the extension. Existing identity and registration forms are unchanged. Archive unused fields to preserve stored values. Review existing entries before changing option lists or repurposing labels. Custom contact fields do not change login email, notifications or account access.

* Set up houses, categories or languages as choice fields. Use date and text fields for leaving dates, reasons, certificate references or alumni details. These are office records and do not issue certificates or alter enrolment.
* Guardian fields belong to an individual learner link. Record verified relationships and pickup authorisation separately for each child. Unlinking removes the record from the directory and contact export. It also blocks subsequent family reads. Re-linking creates a fresh link. No authorisation is inferred from a sibling link or shared address.
* Students with active enrolment and their linked guardians see only fields explicitly shared with them. A guardian sees only their own guardian fields. Teacher records and the learner journal stay private to administrators. The journal is append-only through the API.
* CSV exports include all people of the selected type in this school, identifying columns and fields explicitly enabled for export. The directory search does not restrict exports. Exports and changes are audited without recording the field values in the access log.
* Create departments, associate subjects, then grant teachers their eligible departments and subjects. Turn on assignment restrictions only when the school is ready. A new teaching assignment requires a matching department and explicit subject approval. Existing assignments are preserved. Confirm teacher eligibility after changing the department list.

## Phase 5 — course offerings and subject registration

Before deploying the API, upgrade through tutor20270115_programmes and grant the runtime role SELECT, INSERT, UPDATE on course_offerings and SELECT, INSERT on subject_registrations. Confirm forced school row security on both tables. There is no backfill. Rolling back the API restores full class visibility, so keep registrations closed until the school has verified the release.

School administrators, principals, vice principals and platform administrators use School Configurations → Programmes. A grade with offered subjects and an open academic year are prerequisites.

* Add a course under a new or existing programme name. Level, department and cohort are school-defined labels on that offering. Cohort dates must fit the year and overlap the placement. They describe delivery and do not schedule access. Close registration to prevent new approvals. Use another offering for a different grade or year.
* Select compulsory and elective subjects and enter whole credit units. Zero credits allow a course to use elective counts alone. Blank capacity and maximums are unlimited. Capacity counts current and scheduled registrations. Changes to an offering apply when a manager approves a registration again.
* In Subject registration, search by learner or admission number and review the placement. Select a course and electives, then approve. Approval replaces the subject set for this placement. Restore full class curriculum to release the place. Finish outstanding assignments awaiting marking and quizzes before removing their subjects.
* Approvals are versioned. Existing marks remain stored. Current mark sheets, learner lessons, assignments, quizzes, practice and learner and family timetable views use the approved subjects. Attendance remains class-wide. A new placement starts with the full class curriculum. Review selections after transfers or rollover.

### Learner requests, progression, transcripts and fees

Apply tutor20270116_pathways before deploying the API. Grant SELECT, INSERT and UPDATE on course_requests and SELECT and INSERT on course_awards and course_bills to the school runtime role. Verify forced row security on all three. Existing offerings start with learner requests, credit decisions and course charges disabled. No learner data is backfilled.

1. In School Configurations → Programmes → Courses, use Course rules for each offering. Changes apply to subsequent approvals. Review and approve existing placements again if they should follow the new rules. Finish processing pending requests before editing an offering, or decline stale requests so learners can resubmit.
2. Enable requests and optionally set opening and closing dates in school time. Students use Courses and credits to choose subjects for their own active or scheduled placement and can withdraw a pending request. Approval rechecks the course version, load, capacity and prerequisite. A request does not reserve a seat. Staff can review after the request window ends. Closing the course blocks approval.
3. Set a subject pass mark and either a minimum credit total or required passes in all compulsory subjects. Link each next course to a prior offering. A published pass unlocks that choice for a matching grade and year. Create a separate offering for each alternative pathway. Progression does not move learners between classes or override year-end decisions.
4. Under Subject registration, preview credits before closing the academic year or moving a learner. Complete and lock all subject assessments first. The calculation uses the grade's current category weights across published marks for the class and year. A subject earns its registered credits at or above the saved pass mark. Publishing freezes one decision per placement and locks subject changes. The transcript lists passed and failed courses and sums all earned credits, including repeated attempts. Learners download their own PDF under Courses and credits.
5. School administrators may select a matching grade fee plan, base charge, price per registered credit and due date. Use a plan and period that do not overlap tuition already invoiced. Review invoice posts one unpaid invoice after confirmation. Retrying returns the same number. Posted invoices allow payments through Finance. Course changes affecting price, edits and deletions of posted charges are blocked. Do not enable course billing if adjustments or automatic refunds are required.

## Phase 6 — rooms and dated reservations

Upgrade to tutor20270117_rooms. Grant the runtime role SELECT, INSERT, UPDATE on school_rooms and SELECT, INSERT, UPDATE, DELETE on room_bookings. Verify both tables force school row security.

Open Timetable → Rooms and bookings as an academic manager. Each school maintains unique room names, optional capacity and facility labels. Confirm an existing timetable spelling to associate matching weekly entries without rewriting history. Names match across case and repeated spaces. Use a distinct name for every location. Confirmed names stay fixed.

Choose a school date, book a room and optionally include a teaching assignment to reserve that teacher and class. The calendar combines weekly periods and one-off reservations. Times are local. Adjacent intervals are allowed. New reservations are blocked on configured holidays. Weekly lessons are hidden on those dates. Existing one-off bookings remain visible for review if holidays change. Reschedule edits one booking. Cancellation removes it and records an audit event.

This increment does not change the weekly timetable on learner, teacher or family portals. Individual recurring lesson exceptions, structured assessment and interview links and automatic rescheduling are separate follow-up work.

### Dated lessons, linked reservations and portal visibility

Apply tutor20270118_schedule before the API release. Grant SELECT, INSERT and UPDATE on schedule_rules and SELECT, INSERT, UPDATE and DELETE on lesson_changes to the school runtime role. Both tables force workspace RLS. Existing room_bookings privileges remain required. No existing timetable or booking is rewritten. If rolling back after lesson changes, pause scheduling first. Older readers cannot apply exceptions.

- Open Timetable → Rooms and bookings → Scheduling rules. Opening and closing times and closed weekdays constrain new scheduling in school local time. Existing entries stay in place. The school's calendar holidays suppress weekly occurrences and block new dated reservations. Existing reservations on newly added holidays remain visible for staff review.
- Move lesson changes only the selected date within the same open term. The class, teacher and subject remain linked. Skip lesson releases the original slot. Cancelling a moved reservation leaves the original skipped. Restore it on the original day after checking the slot is free. Resolve exceptions before removing a weekly template.
- Select the assessment date and expand Assessments on this date. Choose the matching teaching assignment, room and time. Only one reservation can be linked to an unlocked assessment. Changing a slot does not change the mark book, assessment date, quiz availability or result publication.
- Schedule interviews through Admissions. Applicant policy and consent still apply. Enable confirmed rooms to restrict venues to the school directory. Panel members plus the applicant must fit. Use a single local day. The existing applicant portal shows the guardian's own active appointment. The timetable shows only occupied time and venue. Rescheduling still replaces scores and queues the existing guardian notification.
- Teachers, active learners and linked guardians see a dated timetable when opening or reloading the page. The weekly template is reference only. Moved lessons appear automatically. Assessment slots and generic assigned bookings are separate opt-ins. Untagged room reservations, applicant data, assessment titles and booking notes stay out of class feeds. Unlinking a guardian blocks subsequent reads.

### Phase 7 · Daily attendance and learner leave

Apply tutor20270119_leave before updating the API. Grant the restricted runtime
SELECT, INSERT and UPDATE on learner_leave_rules and learner_leave, and SELECT,
INSERT and DELETE on leave_marks. Verify forced school row security on all three.
No backfill is required. Keep these tables if rolling the application back.

School Configurations → Learner leave controls requesters, categories, duration,
backdating, required reasons and the inclusive daily attendance lock. Requests are
off until enabled. Blank limits add no restriction to the existing calendar.
Managers review school-wide requests in the class register. The monthly report
uses the selected class and register month and counts only recorded days.
Future approvals appear in the register for teachers to save as excused on the day.
Cancellation reverses only linked marks, subject to open periods and locks.

### Phase 7 · Lesson registers and attendance lock exceptions

Apply tutor20270120_lessons before updating the API. Grant SELECT, INSERT and
UPDATE on lesson_attendance to the restricted runtime role. Check that forced
school row security is enabled. Keep records in place on application rollback.

* School Configurations → Attendance & leave → Edit leave settings enables
  lesson registers per school. Existing schools stay on daily attendance.
  A teacher opens Attendance for a class and subject, chooses the school date
  and selects Lesson attendance. Managers use the class register.
* A lesson follows its original timetable occurrence, including a moved booking.
  Marked occurrences cannot be moved or skipped and their periods cannot be
  deleted. Only enrolled learners registered for that subject appear. Approved
  leave displays as excused without overwriting a previous lesson absence.
  Recorded present or late lessons conflict with leave approval.
* Daily totals, family attendance and report cards continue to count daily
  marks only. Save the daily register independently. Disabling lesson marking
  hides lesson registers and retains saved marks.
* Set a lock through a school date, then use Add exception. Choose a class,
  locked date, daily or lesson register, inclusive expiry and reason. Only
  managers can use it unless assigned teachers are included. A lesson window
  covers that class's lessons on the chosen day. Revoke a window to end it early.
  Exception windows cannot reopen closed terms, change enrolment or bypass
  teacher assignment checks. Lock changes, grants, revocations and corrections
  are written to the school audit log. Expiry uses the school's local date.

### Phase 8 · Assessment categories and period templates

This increment uses the existing versioned academic configuration. It needs no
schema changes. Deploy the API and web app together. After a school saves
custom categories, retain a compatible reader when rolling back. Older APIs
only recognise standard category names.

1. Under School Configurations → School rules, add school-specific assessment
   categories. Select whether exam weekday restrictions apply. A saved name
   identifies historical assessments. Retire it to stop new assessments.
   Remove or update dependent templates before retiring a category.
2. Under Assessment weights, use school defaults or a grade override. Positive
   weights require a score in each corresponding category. Keep totals at 100%.
   If using fixed percentages, add the category's contribution explicitly.
   Retiring a category keeps existing weights and marks. Changes affect newly
   calculated reports under the current school rules.
3. Under Period templates, set a name, category, first and last day, maximum
   mark and relative weight. Day one is the term start. The inclusive window
   counts calendar days. A template is offered only when its full window fits
   and an eligible date exists. Review the draft and apply now or schedule it.
4. In a new assessment, choose a template or enter details manually. The first
   allowed date is suggested using holiday rules and applicable exam weekdays.
   The date must stay in the window when using a template. The mark and weight
   are editable. No assessments are created automatically. Existing assessment
   dates and scores are unchanged when a template changes.

Standard assignment and quiz integrations continue to use their existing
categories. Custom categories are available for manually created assessments.

### Phase 8 · Grade book, moderation and analysis

Apply tutor20270121_gradebook before the API. Grant the restricted runtime
SELECT and INSERT only on grade_events. Verify forced school row security.
Retain grade_events when rolling back an application. Once a school opts in,
older API builds cannot interpret the new policy or enforce moderation.
Restore a compatible build before accepting writes.

All additions under School Configurations → School rules → Grade book are
optional. Review changes and apply now or schedule them in school local time.
The existing calculation is unchanged until a contribution is enabled.

- Moderation off retains ordinary publication. Manager mode requires a
  submitted and approved sheet. Independent mode also excludes the submitter
  and recorded manual markers, editors and override authors from approval.
  Allow for another authorised manager before selecting this mode. Activity
  before this release cannot be reconstructed.
- Teachers use Marks → Moderation and history after saving all marks or
  absence statuses. Managers review in Results → Mark book. Each action
  requires a note. Return for correction or approve. Publish and lock from
  Assessments only after approval. Changes invalidate approval. Publication
  rechecks the sheet and the roster. Existing released marks are not backfilled.
- Manager overrides apply to saved, unpublished manual scores in an open term.
  Select a learner, give a replacement mark and record a reason. Linked grades
  remain controlled by their source. Review history includes the actor, time
  and before and after values. Published or locked sheets cannot be overridden.
- GPA uses the highest eligible school threshold on each scored subject. With
  credits off, each subject counts once. With credits on, use the default
  credits, subject values and optionally the registered programme units, in
  increasing precedence. Zero credit carries no GPA weight. Missing required
  scores leave GPA incomplete. Excused subjects carry no points or credits.
  Credits are reported against the school's pass mark for scored subjects.
  These figures never post course awards, transcripts or charges.
- Attendance blends the recorded daily rate with the academic mean. Present
  gets full credit and absent gets zero. Set the value of late and excused
  days or exclude excused days. With no eligible days the blended mean is
  incomplete. Lesson marks never add days. The blend affects term averages,
  ranking and progression totals. Subject marks remain unchanged. GPA and
  blended averages round half up to two decimals after the existing subject
  calculations.
- Results → Performance provides the term register, subject statistics,
  grade distribution, missing and exempt marks and class positions. Choose
  a class and term. These reports use published marks and exclude incomplete
  records from positions. Ties share a position. The optional pass threshold
  controls the subject pass-rate column.
- Save snapshot captures the current reports, policy, assessment definitions
  and marks. Use Version to revisit a saved set. This is a private academic
  record. It does not publish reports or send email. Reviewed PDFs remain the
  stored version until the existing preview and publication process issues a
  replacement. Schools using on-demand PDFs still generate them on request.

## Phase 9 — Learning paths

Apply tutor20270122_paths before starting the API. Give the application role
SELECT, INSERT and UPDATE on learning_paths and only SELECT and INSERT on
lesson_progress. Both use forced school row security.

- In School Configurations, choose Learning paths in school rules. The learning
  module must be available. Enabling paths and allowing teacher management
  are independent opt-ins. Changes support the usual review and scheduling.
- Managers use Learning centre → Lessons → Learning paths. Select a class and
  subject with published lessons. Teachers with permission use Learning paths
  in a current assignment, publish their own lessons and manage their own paths.
  A manager can edit any path. If a manager adds another author's lesson to a
  teacher path, that teacher must remove the unavailable step to save a change.
- Choose lessons, reorder and save a draft or publish to the class. Paths stay
  attached to that class and subject until withdrawn. Progress lists show only
  current eligible enrolments. A new enrolment starts fresh.
- Students use Learning materials → Learning paths. Ordered paths require
  earlier steps to be completed first. Reading published lessons remains
  unrestricted within the enrolled course. Self-reported completion has no
  effect on assessments, marks or informal practice.
- Withdrawing a path or disabling paths preserves progress. Only steps in the
  current list count. Removing and restoring a step restores its completion.

## Phase 9 — Online quizzes and skills portfolios

Apply tutor20270123_quizzes before starting the API. It extends the existing
school-protected assessments and quiz_attempts tables. No settings or attempts
are backfilled. Before release, finish marking any legacy attempts attached
to assessments that have already been published. Publication now closes
delivery, even without a lock. Existing published results remain unchanged.

### School rules

Open School Configurations and review Online quizzes and Skills portfolios
separately. The existing review, effective date and history apply. Each new
online quiz, test or exam takes a copy of the active school's quiz rules
when a manager opens it. Reopening does not reset this copy or any attempts.
Previously opened quizzes retain one untimed attempt with no passing threshold.

- Minutes empty means untimed. Setting minutes enables automatic submission.
  Starting an attempt starts its clock before questions are shown. The server
  persists each acknowledged draft. Resume retrieves the original deadline
  and answers. A stale write cannot replace a newer draft.
- At the deadline, only the last server-saved answers count. Browser closure
  and loss of connectivity do not pause a timer. The API also sweeps expired
  attempts every 15 seconds and on restart. Closing may take a polling cycle.
  Failed processing is retried. Check server logs for deferred attempts after
  changes to enrolment or academic periods. A changed roster does not grant
  permission to write an out-of-scope grade.
- Attempts include the first sitting. Clear the limit for unlimited retakes.
  The next sitting is available after marking, subject to the limit and any
  stop-on-pass rule. Written responses require staff marking.
- Select first, latest, highest or average. Every fully graded sitting records
  its raw score and the resulting grade book score at that point. Averages
  round half up to two decimal places. The optional pass threshold compares
  this grade book score against the maximum as a percentage. The grade book
  keeps one result per learner and assessment. Managers publish separately.
  Publication waits for open attempts and marking, and follows moderation.

### Skills

Use the Skill or topic name field when writing quiz questions. Enable skills
portfolios and optionally list exact topic names in school rules. Empty means
all tagged topics. Current class and subject registration determine access.
Learners open Learning materials → Skills portfolio. Teachers select Skills
portfolios for a current course. Managers use Learning centre → Lessons →
Skills portfolios and choose a class and subject.

Evidence comes from graded attempts on published assessments in the learner's
current class and academic year. Enabling the feature includes qualifying
existing evidence. Each topic is grouped by subject and sitting. Select all
points, the latest sitting or the best sitting for each skill. The minimum
counts distinct sittings, including retakes. Clear the threshold for progress
only. Changing portfolio rules recalculates the view without editing marks,
questions, published reports or informal practice.

## Phase 10 — Fee planning preview

Apply tutor20270124_fee_drafts and grant the runtime SELECT and INSERT on
fee_drafts. Forced school row security restricts reading and appending. Each
edit stores a new revision. Concurrent changes to an older revision are
rejected. No plans are created automatically.

School administrators, bursars and accountants can open Fees & Billing →
Fee planning. Select an academic year that has not closed and a grade with
a class at the school. Name each item, enter the amount in school currency
and choose a fixed or percentage discount per item. Percentage discounts
round half up to the nearest cent on each line.

Use one due date for a single payment. Generate dates at a chosen number
of months apart or add custom dates. Generation preserves the original
day where possible and otherwise uses the last day of that month. Adjust
relative weights after generation. All dates must be inside the chosen year.
The server allocates whole cents proportionally, distributing leftover
cents by largest remainder and then earliest date. Review the schedule
before saving. Copy a draft to compare a different grade or year.

These are per-learner proposals only. No enrolment is assigned to a draft.
Existing fee plans, learner invoices, credit applications and payment
collection remain on the existing billing workflow. Do not use the existing
billing button to test a draft. The next stage requires separate learner
assignments, batch comparisons, exceptions and duplicate prevention.

## Phase 10 — Reviewed learner billing

Apply tutor20270125_fee_runs before the API. The runtime needs only SELECT
and INSERT on fee_actions and fee_drafts. Both tables force school row
security. Existing invoices keep their original fee_plan_id. A new learner
invoice instead references a school-local assignment through assignment_id.
Each assignment can issue at most one invoice per due date. Do not downgrade
after posting learner invoices. The old schema cannot represent their source.

### School setup and review

1. Set the school billing period and payment rules in Student fees. Configure
   academic years and enrolments, then save the school's grade drafts in Fee
   planning. No standard quarterly plan is needed for an assigned learner.
2. In Fees & Billing → Learner billing, select the academic year. School
   administrators manage the school-wide settings. Administrators, bursars
   and accountants manage plans, preview and confirm batches and view reports.
   Cashiers retain the existing receipt workflow.
3. In Learner plans, assign a specific draft revision to a placement. Changes
   to the original draft do not silently change the assigned amounts.
   An additional fixed learner discount requires a reason. The schedule
   redistributes the discounted total using the selected weights. Holds
   and assignments prevent the standard billing workflow from automatically
   creating a second plan for the same period. Release restores standard
   billing for unissued plans. Posted assignments are immutable.
4. Review a sample under Bulk invoices before enabling posting. The school
   controls whether to include reserved seats, apply credit automatically
   and stop the whole batch on exceptions. Posting, scheduled placements
   and automatic credit on new plans default to off. Existing direct grade
   billing and course registration invoices remain separate.
5. Select learners individually or select the filtered list. Check amounts,
   due dates, credits and skipped rows. Confirming creates invoices only for
   eligible learners. A changed preview requires fresh review. Only the
   reviewer can post that preview. Replaying the same request returns its
   saved outcome. A new preview skips issued or overlapping school fee
   invoices even if already paid. Zero instalments do not generate bills.
6. Exceptions shows current problems. Correct the source data, assign another
   draft or record a hold. Batch history retains skipped and successful rows.
   Select exceptions from history for a fresh review. Under strict posting,
   a conflict rolls back the entire batch. Otherwise each learner's invoices
   and allocations are one unit of work.
7. Allocate credit reviews the learner's existing positive credits from
   payments at this school against outstanding invoices overlapping the
   selected year, earliest due first. Automatic application at issue targets
   the reviewed new invoices only. No money is transferred and no receipt is
   created by a batch. Residual credit stays with the learner.
8. Collections covers the school for the selected date range. Receipts use
   payment dates in school local time. Invoice totals use due dates and
   current balances, including amounts settled outside the range. Credit
   is part of allocations. Only allocations recorded after this migration
   distinguish credit from direct payment. Historic values are not guessed.

### Phase 11 · Family invoice PDFs

1. Deploy after the Phase 10 billing migration. This increment reuses
   school-scoped, append-only fee actions. Downloads start disabled.
2. In Finance → Invoice access, an administrator can enable downloads,
   include settled invoices, set the earliest issue date (inclusive, UTC)
   and supply public fee enquiries and payment instructions. A blank date
   includes historical invoices. Avoid secrets. Concurrent edits require
   reloading. No setting changes existing statement access.
3. From the parent portal fee statement, select Invoices → Invoice PDF.
   Tutor checks the guardian link, active enrolment, school, learner and
   policy on each request. Removing access prevents future downloads.
   Files already saved on personal devices cannot be withdrawn.
4. PDFs reflect current balances and current guidance. Paid invoices omit
   payment instructions. Assigned plans use their recorded currency.
   Legacy invoices use school currency, so check historical currency
   before enabling older records. The issue date uses the database
   timestamp and assumes the standard UTC database timezone.
5. This release does not send reminders, create checkout sessions,
   process callbacks or post receipts. Keep online collection gated
   until provider configuration, settlement ownership, sandbox replay
   checks and reconciliation are in place.

## Phase 11 payment operations

Under Finance → Payment settings, school administrators opt in separately for each school.
Provider names are public labels. They also identify the method used on posted receipts.
Do not enter credentials. There is no external gateway or live payment action.

- Guardian reminders go to portal announcements on the selected days relative to the due
  date, starting at the selected local hour. The worker checks every five minutes.
  Blank days disable reminders. A missed day is not backfilled. A scheduled marker
  in fee_actions points to the authorising settings revision and survives notice deletion.
- Enable Invoice access and sandbox checkout to test an outstanding invoice under
  Parent portal → Fees. Approve, decline, cancel or simulate an amount discrepancy.
  Reconciliation compares the simulated settlement with the frozen amount and current
  invoice balance and currency. With automatic review off, use Reconcile on pending rows.
  A matched simulation never settles an invoice. Review exceptions by testing again.
- Statement comparison accepts CSV with header `reference,amount,currency`. Paste up to
  1,000 rows for one configured provider. Review missing, repeated and mismatched rows
  before correcting data at its source. Comparison records summary counts only.
- Enable receipt export with two distinct accounts for a full snapshot of posted receipts.
  The CSV has paired debit and credit rows. Existing receipts have no currency snapshot,
  so both statement comparison and export assume the current school currency. Confirm
  historical currency before use. Deduplicate by receipt number on subsequent imports.
  Sandbox records never enter this export.

Disable each option to stop new activity. Existing audit history remains available.
No schema changes are required.

## Phase 12 · Leaving school and graduation

Run the additive tutor20270126_leavers migration before updating the application.
It adds a nullable departure identity to the existing school-scoped enrolment.
Roll back application images without removing the column. Removing it would lose
historical names and admission numbers. Existing previews need a fresh review.

In Academic year-end → Leavers and alumni, a school administrator can independently
enable individual year-end departures, graduate and leaver registers, registrar
read access, leaving certificates and separate administrator-only invoice checks.
Every switch starts off. The certificate heading, signatory and note are editable.
The register uses the school calendar date and includes closed enrolments only.

- A departure requires an individual reason and no next class. The atomic rollover
  closes membership for departing learners. No fee lookup participates in confirmation.
- New departures retain the admission number and name visible before closure.
  Earlier records without an identity are flagged for review. No historical identity
  is guessed or imported from another school. Certificates omit reasons and finances.
- The invoice check groups open balances by currency. Legacy invoices use school currency.
  It does not apply credits or change any payment.
- Per-row retries, reversal checks and ceremony registration remain separate follow-up work.

## Phase 12 · Placement review and graduation ceremonies

Apply tutor20270127_progression and refresh the existing runtime grants before
starting the API. The progression_events table has forced school row security and
append-only access. Preserve it if rolling back the application.

In Academic year-end → Leavers and alumni → Register settings, school administrators
can enable corrections, course assignment, fee plan assignment and ceremonies
separately. All four start disabled. No existing school is opted in.

- Check one decision at a time while drafting. The final preview and year change
  still validate the complete roster and commit as one transaction.
- Placement review uses the exact new enrolment IDs recorded on new completions.
  Previous runs remain read-only. Change a current continuing learner’s class with
  a reason or reverse the most recent correction. The original signed-off run stays
  in history. This does not reopen closed years or restore a departed learner.
  Grade order, capacity, attendance, reports, assessment activity, leave, pending
  transfers, finance and registration dependencies can prevent changes.
- Initial course and fee plan assignments can be made together. A rejected selection
  rolls back both, records a failed row and allows a retry. Correct a stale selection
  before resubmitting. Existing assignments use their original management screens.
  No invoice, payment or credit is created here.
- Create ceremonies for a graduating school year. Restrict them to selected course
  offerings or allow all verified graduates in that year. Configure the venue, date,
  total seats, guests per graduate and document checklists. Staff verify documents
  outside Tutor. Only the confirmation and guest names are stored with the booking.
  The reservation count includes graduates. Cancel a booking to release its seats.
  Closing registration keeps the roster and does not alter graduation outcomes.

## Phase 13 — Hostels, beds and rent estimates

- Apply `tutor20270128_boarding` and refresh runtime grants before starting the
  updated API. Verify forced row-level security on all four boarding tables.
  Boarding starts disabled for every school.
- In Operations → Hostels and rent, school administrators can enable boarding,
  choose the term rate and proration rule, and configure rooms, bed labels,
  maintenance holds, assigned wardens and room rate overrides. Bursars start with
  read-only access. Wardens manage stays only in their assigned rooms.
- Reserve within an open term. The departure date is exclusive and may be the
  day after the term ends. Check-in and checkout use the school's local date.
  Checkout releases the remaining nights.
- Reservations retain the agreed rate, school currency, term length and rule.
  Full-term rent applies to any positive stay. Per-night estimates multiply
  term rent by occupied nights divided by total term nights, rounded half up
  to two decimal places. Until check-in or checkout, planned dates supply the
  corresponding estimate. Cancelled and same-day stays show zero. Overstays
  require review. Estimates do not create invoices or change balances.

## Learning community

Apply `tutor20270129_community` after the boarding migration and refresh runtime
grants. The community starts disabled. Under Operations → Learning community,
a school administrator can enable participation, public exchange, student group
creation and sharing independently. Assign staff to review Reports before opening
the community. Check the school policy for student participation before opting in.

- Active students and prefects open Learning community in the student portal.
  They choose a group before composing a text post. The group and a generated
  learner alias are displayed in the composer. Aliases differ between groups.
- Public titles and topics are discoverable across schools when both schools
  enable the community and public exchange. Students join before reading posts.
  Turning off exchange hides these groups from students until re-enabled.
- Private titles and topics are discoverable within the host school. The
  creator approves requests. Membership is required to read discussions.
  Group visibility is fixed. Close a group to withdraw it.
- Shares reference the source inside its original group. Removing the source
  hides its reshares. Disabling sharing prevents new shares. Existing discussions
  remain stored when participation is paused or a member leaves.
- Host school administrators can review discussions and reports even while
  participation is paused. They can dismiss a report, remove content, block a
  member or close a group. A block stops participation and leaves prior content
  available for review. Remove inappropriate posts separately.
- Text is user supplied. Remind learners to avoid personal details. The initial release
  does not provide direct messaging, external publication, media uploads or
  automated content screening. Use Refresh discussions to retrieve updates.

### Optional learning tools

Install the updated backend requirements and apply `tutor20270130_social` before
updating the web app. The migration extends existing tables under the same RLS
policies. No school settings are automatically enabled. Under Operations →
Learning community, select each tool separately. A learner needs the tool enabled
by both their own school and the group host. Host administrators can still review
content for moderation. Turning a tool off hides it without deleting records.

- Profiles are group-specific introductions, subjects, colours and learning goals
  attached to an alias. Updating one replaces the visible profile in that group.
- Rich posts support a heading, code or formula text, one illustration and a poll
  with two to six distinct choices. Each member can change or withdraw their vote.
  The server decodes a static JPEG, PNG or WebP and writes a smaller JPEG without
  original metadata. Images are stored with the post and are not public URLs.
  Review moderation and storage capacity before enabling uploads.
- Stories are text cards. The host and participating school set lifetimes in hours.
  At creation the shorter duration applies. Expiry hides content from learners
  and retains it for host moderation. Refresh an open page to see changes immediately.
- Configure up to eight reaction names. Only shared names can be used. Like is
  separate. Sharing remains restricted to ordinary posts in their original group.
- Chat messages are visible to the group. Group owners start and end timed live
  study rooms with a shared question and answer thread. The shorter school time
  limit applies when the room starts. Chat and live views poll every four seconds
  while visible. There is no private inbox, audio or video calling.
- Activity alerts count new posts, stories, messages, rooms and replies from
  other members. Mark a group read to reset the count. These are in-app counts
  refreshed on navigation or polling, without email or device push.
- Discover searches titles, text and code in joined groups and ranks matches by
  likes and reactions, with the most recent first for ties.

### Connections and media

Build the API image with FFmpeg and the updated Python dependencies. Apply
`tutor20270131_connections`, refresh runtime grants, then roll out API and web.
All new tools default off. Review storage, notifications, consent and safeguarding
with the school before activation in Operations → Learning community.

- Profiles can accept an optional photo. Images are resized and re-encoded.
  In public groups a photo can identify its owner to participating learners.
  Enable photos only where this is appropriate. Disabling photos hides them from
  learners. It does not erase previously stored content.
- In a joined group with rich posts, enable videos and PDFs separately. The
  stricter upload limit applies across schools. Ensure the reverse proxy accepts
  that size plus multipart overhead. The processor re-encodes MP4 and WebM to
  MP4 and rebuilds PDFs from up to 30 image pages. This removes active links,
  selectable text and accessibility tags. Original uploads are temporary.
  Processed files remain in PostgreSQL. Keep media decoders up to date.
- Enable live rooms and whiteboards for shared drawings. Strokes inherit room
  expiry and moderation. Up to 300 visible strokes per room are supported.
- Recommendations are restricted to joined groups and use followed authors,
  likes and saves. No school records are used for ranking.
- Following and private messages are available within same-school private
  groups only. Each learner follows and separately allows private contact.
  Opening a private group shows the study partner selector. Blocking or
  withdrawing consent ends contact. History is retained and can reappear
  if both learners restore contact. Use Reports to review reported messages
  and call invitations. The app does not record call media. Private messages
  are stored in the school database and are not end-to-end encrypted.
- Voice and video require private contact, a configured TURN relay, invitation
  acceptance and explicit media permission. Active participants must keep the
  study partner view open. Call state is polled. Closing the view stops local
  media. Call limits are set per school. An expired call is excluded from
  the active list. No direct peer fallback is provided.
- Device alerts cover private messages and invitations. The learner must opt
  in on a personal device. Only a generic notice is sent. Delivery is best effort.
  Disable alerts on that device before sharing it. A browser subscription is
  tied to the browser profile, so do not share one between learner accounts.

#### Service provisioning

Provide `TUTOR_COMMUNITY_SERVICES` to the API using the deployment secret store.
Its JSON object is keyed by school UUID. Each value may contain the following
independent objects. Never put credentials in the web bundle or school policy.

- `turn` contains `urls` (one TURN or TURNS URI) and `secret` (TURN REST shared
  secret). Use a trusted relay configured for temporary credentials. Only
  short-lived credentials are returned after a call has been accepted.
- `push` contains `public` and `private` VAPID keys, `subject` (contact URI)
  and `hosts` (a list of exact trusted Web Push endpoint hostnames).
  Missing configuration keeps delivery unavailable. No provider is selected
  by default.

Before enabling for students, exercise two consenting test accounts over the
school relay, including revocation, device permissions and hang-up. Verify a
generic notification on a subscribed physical device and subsequent unsubscribe.

## Phase 13 · Rent invoices and reports

Apply `tutor20270201_rent` before updating the API. It adds a unique invoice
owner index and a school and learner scoped foreign key. Schedule the index
build during low activity. Existing stays remain unbilled. Downgrade refuses
to discard existing rent links or exceptions.

Open **Operations → Hostels and rent → Boarding settings**. Each school starts
with estimates only. Select manual approval or automatic invoicing at checkout.
Choose the number of days to pay from the issue date. Bursar access and posting
are separate permissions. Automatic billing also runs for authorised warden
checkouts. Wardens have no access to allocations or manual posting.

- Billing uses the reserved rate and actual nights. The checkout date is excluded.
  No invoices are issued for cancelled, same-day or zero-rent stays. An existing
  full-term charge blocks further rent for that learner and term. A full-term
  charge is also blocked if a partial stay has already been invoiced.
- Changing mode never runs a backfill. Review earlier stays against existing
  charges before manual approval. Overstays need explicit approval. Check the
  school currency, open term and current enrolment before retrying exceptions.
- Review **Rent after checkout** against Finance. Totals include only matched
  invoices in the selected view, grouped by currency. Resolve discrepancies
  in Finance. Retrying never overwrites a payment or duplicates a linked invoice.
- Export the current bed register or filtered rent report as CSV. These files
  contain learner information and should be stored securely.

## Phase 14 · School rollout review

In **School Configurations → Rollout review**, a school administrator selects
reports and writes the school's checklist. No reports are selected by default.
Save a new plan to restart review or clear the selection to defer all reports.
Platform administrators must also select a school. The last ten decisions are
shown from the existing school audit log. No schema change is needed.

- Enrolment compares current active placements with distinct learner IDs.
- Finance compares invoice balances and amounts paid against payment allocations
  for the same school and learner. Totals cover all years. Verify historical
  currency consistency before using the school currency for reporting.
- Boarding checks unresolved rent errors, linked charge amounts and reservation
  records for occupied beds.

Review the source registers for exceptions. Refresh after corrections. For a
pilot, include role and cross-school tests, mobile accessibility, training,
backup restoration and rollback practice in the checklist. Keep evidence outside
the review and enter a reference without personal information. Approval covers
only the displayed aggregate snapshot. A change in totals prompts review again.
Changes that preserve those totals require separate source-record checks.

Approval is an administrative record. It does not switch on modules, migrate
learners, execute recovery, send notifications or change balances. Arrange the
school owner's acceptance and a separate release before enabling any module.

### Phase 14 · Readiness and migration controls

**School Configurations → Rollout review** keeps plans, evidence and decisions in
the existing school audit log. No migration or school activation runs on deployment.
The school administrator chooses the target date, reports, local checklist,
training roles, exercise, recovery interval, restoration time target, permitted
learner fields and CSV batch limit. Optional controls start empty. A new plan
starts a fresh evidence cycle. Refresh to recompute the current status using the
school's local date, staff memberships, latest evidence and report totals.

- Admissions compares enrolment decisions with placements at the same school.
  Daily attendance checks placement dates and academic years. Learner profiles
  checks school links and counts record revisions. Use **Export totals CSV** to
  compare all selected reports with the school's signed source totals. Investigate
  differences in the relevant registers before approving.
- Enter a training exercise and select the roles responsible. Staff see only
  their current assignment on their dashboard. Have a teacher demonstrate
  attendance for a sample class, a bursar reconcile a sample payment, and an
  administrator demonstrate restricted access and reversal. Adapt the exercise
  to the selected roles. Record each person's result and evidence reference
  after observing the exercise. A failed assessment reopens the requirement.
- Choose a recovery interval to require a test. Record actual minutes rounded
  up and a reference to the offline result on the test day. A failed, expired
  or over-target test prevents approval. The browser never restores a database.

#### Importing existing learner profile values

Select the learner profiles report and active, single-value student fields from
School records. Set a maximum of 1–500 rows. Use a UTF-8 CSV file of up to 500 KB,
one field per batch, with the header `admission_number,value`. Keep leading zeros.
Use synthetic values during training. Select the destination, preview, confirm
the count and check family visibility before importing. The preview writes an
audit reference without storing the raw CSV. Missing, inactive or duplicate
learners, existing values, unsupported fields and invalid data block the batch.

Verify the affected profiles and totals. **Reverse batch** removes only the
values added by that import and preserves profile revisions. The most recent ten
batches appear in the workspace. Later field settings or profile edits block
reversal. Review those records individually. Disable further imports by clearing
the permitted fields and row limit. Rollout approval and deferral are separate
from the import permission. This tool never creates identities or imports money.

#### Offline restore drill

Run as an unprivileged operator in an isolated environment with matching
PostgreSQL binaries on PATH. Use only a trusted full PostgreSQL custom archive.
The dump contains sensitive data for all tenants. Keep it on an authorised
encrypted test host with sufficient temporary space. Never upload it to Tutor.
Prepare a JSON file with counts for the selected school at the backup snapshot,
using the keys `student_enrollments`, `fee_invoices`, `school_records` and
`tutor_access_log`. Run from the repository root.

```sh
python scripts/tutor-restore-drill.py "$ARCHIVE" "$SCHOOL_UUID" "$COUNTS_JSON"
```

The tool creates an ephemeral loopback-only cluster, restores the dump without
ownership or grants, compares all four counts, and tests forced isolation of
school records and the access log using a restricted role. It stops the cluster
and removes its temporary files. Keep a reference to the result. Investigate
nonzero exits before approval. Test attachment recovery, external services and
production role grants separately before an actual recovery.

## Phase 15 · Personalised dashboards

Open **School Configurations → Dashboards** as a school administrator.
Choose a portal to preview a welcome message, compact layout and shortcut order.
Each school has separate layouts for administrators, teachers, learners, families
and other staff. Other staff use the existing services menu. Branding follows
School profile. The logo is off by default. Use a trusted school-hosted logo
before enabling it because remote images contact the hosting server.

The optional administrator attendance chart shows daily register counts for
recorded dates within the selected school-local window. Select a bar or date
to inspect the status breakdown. Days with no records are omitted. The graph
does not infer attendance rates or count unrecorded learners as absent.

Pinning places a shortcut before the school's order. Preferences follow the
signed-in user, school and portal. Disabling pins restores the school order
without deleting prior preferences. Reset order changes the school's defaults.
Saves use the existing school audit log and reject conflicting revisions.
Shortcut ordering never grants access. Existing enrolment and role checks still
apply and the portal's navigation remains available. No schema change is required.

### Phase 15 · Widgets, navigation and notification centre

In **School Configurations → Dashboards**, choose a portal and select which
widgets appear and their order. The school controls the mobile navigation bar,
notification centre and personal pins per portal. The other staff overview
totals apply to management accounts with a management summary. Existing school
service permissions still control access to pages and data.

- The school can set Light, Dark or System and allow a personal override.
  Appearance preferences are scoped to the current school and user. Selecting
  School default clears the override. Turning overrides off retains preferences
  for later use without applying them.
- Personal pins lead the portal navigation. Administrators have a pinned sidebar
  section. The mobile bar shows Home, up to two personal pins, Inbox if enabled,
  and Menu. Home remains first in each portal.
- Admin analytics are opt-in. Enable the relevant chart and keep its widget
  selected. Daily attendance compares each recorded status as a percentage of
  all daily marks over consecutive equal school-local periods. The difference
  is shown in percentage points. Missing periods have no comparison. Application
  status counts cover all intakes and represent current status, not transitions.
- The centre uses stored notifications addressed to the current member in this
  school. Opening it does not change read status. Search, filter by unread, mark
  an item read or unread, or mark the displayed page read. It refreshes on focus,
  when an event arrives and every minute while visible. It sends no external
  messages. Turning off the centre leaves existing portal announcements intact.

Existing settings are read with defaults. No data migration or new database
permissions are required. Test with two separate school memberships before
school rollout and confirm role visibility, mobile navigation and theme reset.

## Phase 16 first release · Operations → Service desk

A school administrator with Operations access opens **School rules** within the selected school. Rules are saved as complete, versioned snapshots. A stale revision requires a refresh. Blank limits leave existing lending and route capacity unrestricted. Renewals, overdue blocking, stock movements, transfers, maintenance and low stock alerts start off.

- Library staff can extend active loans for current learners. Loan days run from checkout or renewal, not the previous due date. Returning books remains possible after changing the rules.
- Transport staff see active passenger counts. Seat limits apply per active route, including reactivation. Remove passengers before reducing a limit below occupancy.
- Inventory staff can search by code, name or location and filter for low stock or maintenance. The threshold is inclusive and school-wide. Transfers move the entire asset record. Use separate codes for individually tracked equipment.
- Maintenance applies to all units on one record and pauses movements and recounts. Close the job with notes, even after new jobs are disabled. Due dates use the school calendar. The desk shows the last 25 movements and jobs. Existing physical recounts remain separate.
- The API uses the selected school and existing role checks. Policy, renewal and asset versions live in the existing school audit journal. Retain these events with the operational database during backup, migration and recovery. No schema migration or automatic updates to existing school records are required.

Before enabling, use a test school to try one loan, a full route, a stock receipt, a transfer and a maintenance job. Confirm a different school retains its own rules. This first release does not include reservations, per-trip registers, barcode scanning, purchasing or recurring work orders.

## Phase 16 additional service desk tools

Open **Operations → Service desk → School rules** in the selected school. Save each school's choices independently. New tools are opt-in. Existing circulation, route and physical stock records remain in place. Back up the tenant audit journal together with those tables. The journal holds policy revisions, reservations, trip snapshots, order workflow state, service schedules, custody and valuations.

- **Labels** — Choose Code 128 or QR. Download a PDF per catalogue title or asset record. Search with a keyboard scanner, a typed ISBN or asset code, or an image on devices supporting BarcodeDetector. Images are decoded locally. Separate physical copies require separate catalogue records for individual labels.
- **Reservations** — Enter calendar days and optionally a maximum per learner. Today counts as day one. The oldest unexpired holds have first claim on available copies. Checkout collects a hold. Renewals pause while someone is waiting. Clearing the days suspends priority and new holds. Outstanding holds can be cancelled and still expire.
- **Attendance** — Enter school trip names, one per line. Choose a route, name and date. The initial register uses current assignments. Mark every passenger aboard, absent or excused. Review the roster before backdating. Corrections retain the original passenger list.
- **Purchasing** — School leadership and procurement officers use the shared suppliers and purchase orders. Use one stock item per order. Enter the reference, units, unit cost and total tax in school currency. Leadership approves. A different approver is required by default and changing this rule cannot relax an existing order. Mark ordered, then receive the full shipment once with stock receipts enabled. Receipts and quantities commit together. The administration status shortcut cannot change these managed orders. No supplier communication, expense or payment is generated.
- **Equipment** — Record a custodian and handover notes, or set a recurring service date and interval per asset. Completing a service advances from the school-local completion date. End a schedule before emptying the stock record. For assets tracked individually, leadership enters acquisition date, cost, residual value and useful life. Estimates use straight-line depreciation for completed months, rounded to cents and capped at the residual value. Return assigned units and retire valuations before changing quantities. No accounting journal is posted.
- **Reports** — Enable the Reports subscription module and the school's report switch. CSV exports contain filtered rows from the staff member's permitted sections. Inventory is current, reservations and loans are open records, attendance uses saved trip registers, and recent movements covers the latest 25 activities. Protect exported learner information as school records.

For a trial, use a disposable school. Start with one labelled book, two borrowers, one route and one asset. Verify reservation priority, saved attendance, supplier approval, single receipt, asset servicing and role-limited exports before enabling the tools for staff.
