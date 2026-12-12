"""Record every formal registration decision and protect accepted places."""
from alembic import op

revision = "market20261212_review"
down_revision = "market20261209_registration"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE ithute_registration_applications
        ADD COLUMN revision integer NOT NULL DEFAULT 0""")
    op.execute("""CREATE TABLE ithute_registration_history (
        application_id uuid NOT NULL REFERENCES ithute_registration_applications(id),
        revision integer NOT NULL CHECK (revision > 0),
        previous_status varchar(20) NOT NULL,
        status varchar(20) NOT NULL,
        reviewer text NOT NULL,
        note varchar(500) NOT NULL DEFAULT '',
        decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (application_id, revision),
        CHECK (previous_status <> status)
    )""")
    # The public form has no national ID. Match all three fields, so relatives
    # can share a phone. Local numbers and their +266 equivalents are identical.
    op.execute(r"""CREATE UNIQUE INDEX ithute_registration_accepted_once
        ON ithute_registration_applications (
          intake_id,
          lower(regexp_replace(btrim(applicant->>'first_name'), '[[:space:]]+', ' ', 'g')),
          lower(regexp_replace(btrim(applicant->>'last_name'), '[[:space:]]+', ' ', 'g')),
          (CASE WHEN applicant->>'phone' ~ '^[0-9]{8}$'
             THEN '266' || (applicant->>'phone') ELSE ltrim(applicant->>'phone','+') END)
        ) WHERE status='accepted'""")


def downgrade():
    op.execute("DROP INDEX ithute_registration_accepted_once")
    op.execute("DROP TABLE ithute_registration_history")
    op.execute("ALTER TABLE ithute_registration_applications DROP COLUMN revision")
