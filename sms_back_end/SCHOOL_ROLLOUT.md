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
