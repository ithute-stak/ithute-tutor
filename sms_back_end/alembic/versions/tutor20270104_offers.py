"""Scope each guardian response and verification code to one approval."""
from alembic import op

revision = "tutor20270104_offers"
down_revision = "tutor20270103_letters"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE admission_applications
        DROP CONSTRAINT ck_admission_application_status,
        ADD CONSTRAINT ck_admission_application_status CHECK (
          status IN ('draft','submitted','under_review','accepted','waitlisted','rejected','enrolled','declined'))""")
    op.execute("""ALTER TABLE admission_mail
        ADD COLUMN verified_by uuid REFERENCES users(id),
        ADD COLUMN code_requested timestamptz,
        ADD COLUMN code_pending boolean NOT NULL DEFAULT false,
        ADD COLUMN code_digest text,
        ADD COLUMN code_expires timestamptz,
        ADD COLUMN decision text CHECK (decision IN ('accept','decline')),
        ADD COLUMN decided_at timestamptz,
        ADD COLUMN guardian_id uuid REFERENCES users(id),
        ADD COLUMN placement text,
        ADD COLUMN starts date""")
    op.execute("CREATE INDEX ix_offer_codes ON admission_mail(school_id,id) WHERE code_pending")


def downgrade():
    op.execute("""ALTER TABLE admission_applications
        DROP CONSTRAINT ck_admission_application_status,
        ADD CONSTRAINT ck_admission_application_status CHECK (
          status IN ('draft','submitted','under_review','accepted','waitlisted','rejected','enrolled'))""")
    op.execute("""ALTER TABLE admission_mail DROP COLUMN verified_by, DROP COLUMN code_requested,
        DROP COLUMN code_pending, DROP COLUMN code_digest, DROP COLUMN code_expires,
        DROP COLUMN decision, DROP COLUMN decided_at, DROP COLUMN guardian_id,
        DROP COLUMN placement, DROP COLUMN starts""")
