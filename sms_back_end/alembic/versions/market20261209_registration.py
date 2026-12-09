"""Formal course registration, separate from anonymous research."""
from alembic import op

revision = "market20261209_registration"
down_revision = "market20261208_catalog"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE ithute_registration_intakes (
        id uuid PRIMARY KEY,
        course_key varchar(120) NOT NULL REFERENCES ithute_research_courses(key),
        label varchar(160) NOT NULL,
        applications_open boolean NOT NULL DEFAULT false,
        opens_at timestamptz,
        closes_at timestamptz,
        capacity integer CHECK (capacity > 0),
        tuition_maloti numeric(12,2) CHECK (tuition_maloti >= 0),
        CHECK (opens_at IS NULL OR closes_at IS NULL OR opens_at < closes_at)
    )""")
    op.execute("""CREATE TABLE ithute_registration_applications (
        id uuid PRIMARY KEY,
        intake_id uuid NOT NULL REFERENCES ithute_registration_intakes(id),
        applicant jsonb NOT NULL,
        consent_version varchar(40) NOT NULL,
        status varchar(20) NOT NULL DEFAULT 'submitted'
            CHECK (status IN ('submitted','under_review','accepted','waitlisted','rejected','withdrawn')),
        created_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute("""CREATE INDEX ithute_registration_queue
        ON ithute_registration_applications(intake_id,status,created_at,id)""")


def downgrade():
    op.execute("DROP TABLE ithute_registration_applications")
    op.execute("DROP TABLE ithute_registration_intakes")
