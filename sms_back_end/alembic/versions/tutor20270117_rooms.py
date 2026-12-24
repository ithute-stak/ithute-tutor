"""Opt-in school room directory and dated reservations."""
from alembic import op

revision = "tutor20270117_rooms"
down_revision = "tutor20270116_pathways"
branch_labels = depends_on = None
tables = ("school_rooms", "room_bookings")


def upgrade():
    op.execute("""CREATE TABLE school_rooms (
        school_id uuid REFERENCES schools(id), id uuid, name text NOT NULL, label_key text NOT NULL,
        capacity integer CHECK(capacity>0), facilities jsonb NOT NULL, revision integer NOT NULL,
        PRIMARY KEY(school_id,id), UNIQUE(school_id,label_key))""")
    op.execute("""CREATE TABLE room_bookings (
        school_id uuid NOT NULL, id uuid NOT NULL, room uuid NOT NULL, day date NOT NULL,
        starts time NOT NULL, ends time NOT NULL CHECK (ends>starts), purpose text NOT NULL,
        size integer NOT NULL CHECK(size>0), assignment uuid REFERENCES teaching_assignments(id),
        teacher uuid REFERENCES teachers(id), classroom uuid REFERENCES classes(id), revision integer NOT NULL,
        PRIMARY KEY(school_id,id), FOREIGN KEY(school_id,room) REFERENCES school_rooms(school_id,id))""")
    op.execute("CREATE INDEX bookings_day ON room_bookings(school_id,day)")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
