# Tutor • one-time physical review

**Both groups are open.** Use one verified draft build, two physical phones and a human evaluator. This packet makes blank records, not a grade. A simulator, automated Orca run or CI pass cannot supply a human result.

## Prepare once

On the offline review computer, verify that the clean checkout matches the full draft SHA and both passing CI runs. From `sms-frontend` with Python 3.12, choose a new empty destination name outside the repository.

```sh
build=$(git rev-parse HEAD)
timeout 15s python3 -B tests/device-packet.py create "$build" ../../tutor-review
```

The command makes synthetic documents, a fixture manifest, a detailed guide, two device records and a blank CSV. It does not install, serve, seed or connect to anything. Keep the output outside source control and cloud sync. Use only a disposable isolated HTTPS test installation of that exact build. If unavailable, record blocked. Never expose the CI server to a network. No production access, backup, delivery, Community, payment provider or real school credentials.

1. Use `device-fixture.json` to set up the two invented schools locally. Give both the same room name. Keep optional modules off in South. Use separate synthetic logins, no real email or phone numbers. Admin A can switch schools, B has the same North role and C can change access independently. Use a separate profile for C and peer tabs in A's profile for account changes.
2. In North, opt into the test workflows only. Use the fixture's school dates and class slots. Give the teacher Grade 1 A. Create three enrolled learners for the three daily marks, a fourth outside enrolment that day, and a future reserved child. Link the first two and the reservation to guardian A, the first to guardian B. Use two local report revisions. Keep downloads off until the export case.
3. Use the two fixture documents and the replacement PDF for a flagged application. For interrupted approval verify both files first. Use estimate-only boarding with one occupied and one held bed, no invoices. Keep the stay current on the local test date. Reset the disposable baseline between cases, never an existing school.
4. Use only the lab’s local fault controls to interrupt a reply or expire a session. Confirm the underlying commit using the isolated request and audit records. If a condition cannot be induced, mark it blocked. Never infer a successful write from a lost reply.

## Run one case at a time

- **M01–M14 · physical devices, 4 points.** Use Android Chrome and iPhone Safari. Start in North with a private draft. Cover app resume, actual OS discard and restoration, and history Back separately. Record whether memory survived, a cached page returned or a fresh load occurred. A normal refresh cannot demonstrate OS discard. Check the first visible frame before interacting. Rotate at offline retry and verify that only the session message and retry action appear. Check revocation with a visible tab too.
- **A01–A14 · human accessibility, 4 points together with the relevant R checks.** Use a hardware keyboard and then the phone’s reader. Use Tab, Shift+Tab, Enter, Space and Escape, then swipe and activate with TalkBack or VoiceOver. Inspect light and dark themes, enlarged text, portrait and landscape, keyboard overlap, contrast, concealed background controls and focus return. Record both theme observations and each variant in the matching row. Check the actual words spoken after checkout reload, booking revision and report confirmation.
- **R01–R05 · interrupted review, no extra points.** Repeat each with touch, hardware keyboard and reader on three paths. For App resume, suspend the app and return with the page still mounted. Separately confirm actual OS discard and restore, then try browser history Back. Record whether the process survived. A fresh page cannot prove that a mounted draft survived. If the approval form was lost, record that outcome and do not recreate it to claim a pass. Check the session retry never submits a decision. The unchanged reviewer alone can explicitly approve once.
- Follow every variant in [the full review guide](tutor-device-review.md). The CSV groups related variants. A failed, blocked or missing variant prevents a pass. Stop a case after five minutes, record the blocker and reset. Stop on private flashes, revoked actions, unexpected writes or missing audit events.

## Capture and check

Fill `devices.csv` once per phone, using the same passing backend and frontend run IDs for both. There are 111 observations per phone (38 restoration, 28 accessibility and 45 interrupted review). In `observations.csv` leave the first seven columns unchanged. Use an ISO timestamp with UTC offset, describe first frame, focus, speech and actual outcome, and give expected versus observed write and audit counts. Use `pass`, `fail`, `blocked` or `unverified`. Keep observations short and sanitized. No links containing tokens, personal data, raw traces, credentials or account IDs.

```sh
timeout 15s python3 -B tests/device-packet.py check "$build" ../../tutor-review
```

The offline check groups remaining case IDs by phone, path, input and reason. Correct any altered or duplicate rows first. Review each failure with the isolated records before retesting. A zero exit only indicates structurally complete entries. Review observations, matching build and CI evidence independently before credit. Retest affected cases after changes. Retain only sanitized evidence and dispose of profiles, fixture files and lab state. No release is authorized.
