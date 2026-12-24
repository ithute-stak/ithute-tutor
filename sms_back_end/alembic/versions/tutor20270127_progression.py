"""School-scoped immutable placement reviews and ceremony reservations."""
from alembic import op

revision = "tutor20270127_progression"
down_revision = "tutor20270126_leavers"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE progression_events (
        school_id uuid REFERENCES schools(id), kind text NOT NULL, scope uuid NOT NULL,
        item uuid NOT NULL, revision integer NOT NULL CHECK (revision > 0),
        actor uuid NOT NULL REFERENCES users(id), data jsonb NOT NULL,
        recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (school_id,kind,scope,item,revision))""")
    op.execute("ALTER TABLE progression_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE progression_events FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY progression_read ON progression_events FOR SELECT USING ({scope})")
    op.execute(f"CREATE POLICY progression_append ON progression_events FOR INSERT WITH CHECK ({scope})")


def downgrade():
    op.execute("SET LOCAL row_security = off")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM progression_events) THEN
        RAISE EXCEPTION 'Retain recorded progression history'; END IF; END $$""")
    op.execute("DROP TABLE progression_events")
