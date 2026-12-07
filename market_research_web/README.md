# Ithute School research portal
Flutter Web, same-origin FastAPI, existing Tutor PostgreSQL. Public anonymous survey; dashboard uses existing Tutor central-auth cookie and platform super-admin role. No names, phones or payment data are collected. Counts are self-reported responses, not verified unique students or confirmed enrolments.

## Deployment
Build `docker build -t ithute-tutor-research ./market_research_web`. Run the image on the existing edge network, e.g. as tutor-research on port 8080. Add a route for /research and /research/* to tutor-research:8080 (preserve path), keeping existing /api routing to Tutor FastAPI with /api stripped. Existing Next.js portal stays intact. Apply existing Alembic upgrade heads before starting revised API. No existing tables are changed. Public URL: https://tutor.ithute.co.ls/research/ . Root hostname can later redirect to research only after confirming existing users have a replacement entry path. Configure trusted proxy and edge rate limits on POST /api/market-research/responses; current application also has a per-process IP limit. Survey responses are anonymous and not deduplicated. Suppress request-body logging.

## Verification
Run flutter pub get, flutter analyze, flutter test, flutter build web --release --base-href /research/. Backend: use existing dependencies, run test_market_research.py, migrate a disposable PostgreSQL database and test anonymous submission and authenticated dashboard. Verify legacy routes and existing SSO.
