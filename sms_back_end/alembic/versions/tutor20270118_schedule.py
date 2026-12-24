"""School calendar controls, dated lesson exceptions and assessment reservations."""
from alembic import op

revision = "tutor20270118_schedule"
down_revision = "tutor20270117_rooms"
branch_labels = depends_on = None
tables = ("schedule_rules", "lesson_changes")


def upgrade():
    op.execute("""CREATE TABLE schedule_rules (
        school_id uuid PRIMARY KEY REFERENCES schools(id), data jsonb NOT NULL)""")
    op.execute("""CREATE TABLE lesson_changes (
        school_id uuid REFERENCES schools(id), period uuid REFERENCES timetable_entries(id),
        original date, booking uuid, PRIMARY KEY(school_id,period,original),
        UNIQUE(school_id,booking), FOREIGN KEY(school_id,booking) REFERENCES room_bookings(school_id,id))""")
    op.execute("""ALTER TABLE room_bookings ADD COLUMN assessment uuid REFERENCES assessments(id),
        ADD UNIQUE(school_id,assessment)""")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("ALTER TABLE room_bookings DROP COLUMN assessment")
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
