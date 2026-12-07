# Ithute School research portal
Flutter Web, same-origin FastAPI, existing Tutor PostgreSQL. Public anonymous survey; dashboard uses existing Tutor central-auth cookie and platform super-admin role. The questionnaire collects no direct identifiers. Adults may separately opt in to enrolment contact using their name and phone; that data is linked by response reference and restricted to platform super-admins. No payment data is collected. Counts are self-reported responses, not verified unique students or confirmed enrolments.

## Deployment
Build `docker build -t ithute-tutor-research ./market_research_web`. Run the image on the existing edge network, e.g. as tutor-research on port 8080. Add a route for /research and /research/* to tutor-research:8080 (preserve path), keeping existing /api routing to Tutor FastAPI with /api stripped. Existing Next.js portal stays intact. Apply existing Alembic upgrade heads before starting revised API. No existing tables are changed. Public URL: https://tutor.ithute.co.ls/research/ . Root hostname can later redirect to research only after confirming existing users have a replacement entry path. Configure trusted proxy and edge rate limits on POST /api/market-research/responses; current application also has a per-process IP limit. Survey responses are anonymous and not deduplicated. Suppress request-body logging.

## Verification
Run flutter pub get, flutter analyze, flutter test, flutter build web --release --base-href /research/. Backend: use existing dependencies, run test_market_research.py, migrate a disposable PostgreSQL database and test anonymous submission and authenticated dashboard. Verify legacy routes and existing SSO.

## Release gates
- Deploy the existing Tutor API release after a verified PostgreSQL backup and Alembic upgrade heads, including the three market-research migrations.
- Build the research image from the same reviewed commit. Attach only to the existing Tutor-facing network; do not publish its port to the internet.
- In the existing Tutor virtual host, route only /research and /research/* to the research container; keep the current root, SSO, /api and all sibling products unchanged.
- Validate reverse proxy configuration before reload. Do not replace the complete shared edge template or renew shared TLS merely to add a path.
- Run `sh scripts/ithute-tutor-research-smoke.sh https://tutor.ithute.co.ls` from a trusted host. It is read-only and checks anonymous access and admin denial.
- Verify administrator sign-in and the responsive dashboard with a real session. Review data retention and consent withdrawal procedures before advertising.
- Roll back the research route and container independently if required. Do not downgrade or delete survey tables as a rollback, as that would destroy collected data.

The separate research container requires the production operator to identify the actual Tutor network and active reverse proxy configuration. No server-specific network names or credentials are assumed.
