"""Opt-in school accommodation. One bed and one learner per school night."""
from alembic import op

revision = "tutor20270128_boarding"
down_revision = "tutor20270127_progression"
branch_labels = depends_on = None
tables = ("boarding_policy", "boarding_rooms", "boarding_stays", "boarding_nights")


def upgrade():
    op.execute("""CREATE TABLE boarding_policy (
        school_id uuid PRIMARY KEY REFERENCES schools(id), data jsonb NOT NULL)""")
    op.execute("""CREATE TABLE boarding_rooms (
        school_id uuid REFERENCES schools(id), id uuid, data jsonb NOT NULL,
        PRIMARY KEY(school_id,id))""")
    op.execute("""CREATE UNIQUE INDEX boarding_room_names ON boarding_rooms
        (school_id,lower(data->>'campus'),lower(data->>'hostel'),lower(data->>'room'))""")
    op.execute("""CREATE TABLE boarding_stays (
        school_id uuid REFERENCES schools(id), id uuid, room uuid NOT NULL, bed text NOT NULL,
        student uuid NOT NULL REFERENCES students(id), term uuid NOT NULL REFERENCES academic_terms(id),
        arrival date NOT NULL, departure date NOT NULL, CHECK (arrival < departure),
        status text NOT NULL CHECK(status IN ('reserved','in_house','cancelled','departed')),
        terms jsonb NOT NULL, checked_in date, checked_out date,
        PRIMARY KEY(school_id,id), FOREIGN KEY(school_id,room) REFERENCES boarding_rooms(school_id,id))""")
    op.execute("""CREATE TABLE boarding_nights (
        school_id uuid, stay uuid NOT NULL, room uuid NOT NULL, bed text NOT NULL,
        student uuid NOT NULL, night date NOT NULL, PRIMARY KEY(school_id,room,bed,night),
        UNIQUE(school_id,student,night),
        FOREIGN KEY(school_id,stay) REFERENCES boarding_stays(school_id,id))""")
    op.execute("CREATE INDEX boarding_stay_nights ON boarding_nights(school_id,stay)")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY boarding_scope ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("SET LOCAL row_security = off")
    for table in reversed(tables):
        op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT 1 FROM {table}) THEN
            RAISE EXCEPTION 'Preserve school boarding records before downgrade'; END IF; END $$""")
        op.execute(f"DROP TABLE {table}")
