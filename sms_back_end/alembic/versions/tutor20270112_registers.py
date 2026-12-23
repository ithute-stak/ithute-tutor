"""Optional school-owned registers alongside the original intake."""
from alembic import op

revision = "tutor20270112_registers"
down_revision = "tutor20270111_monitor"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE admission_registers (
        id uuid PRIMARY KEY, school_id uuid NOT NULL REFERENCES schools(id),
        revision integer NOT NULL CHECK (revision > 0), definition jsonb NOT NULL)""")
    op.execute("""CREATE UNIQUE INDEX school_register_name
        ON admission_registers(school_id, lower(definition->>'name'))""")
    op.execute("ALTER TABLE admission_registers ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE admission_registers FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY tutor_workspace ON admission_registers USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE admission_registers")
