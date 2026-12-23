"""Opt in newly published reports to school reminder schedules."""
from alembic import op

revision = "tutor20270110_auto_reminders"
down_revision = "tutor20270109_tracking"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE tutor_report_activity
        ADD COLUMN auto_address text,
        ADD COLUMN auto_count integer NOT NULL DEFAULT 0,
        ADD COLUMN auto_last_at timestamptz,
        ADD COLUMN auto_status text""")
    op.execute("""CREATE INDEX tutor_auto_reminders ON tutor_report_activity(school_id,published_at)
        WHERE auto_address IS NOT NULL AND opened_at IS NULL
        AND downloaded_at IS NULL AND confirmed_at IS NULL""")


def downgrade():
    op.execute("DROP INDEX tutor_auto_reminders")
    op.execute("""ALTER TABLE tutor_report_activity DROP COLUMN auto_address,
        DROP COLUMN auto_count, DROP COLUMN auto_last_at, DROP COLUMN auto_status""")
