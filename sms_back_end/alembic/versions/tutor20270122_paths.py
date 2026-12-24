"""School learning paths and enrolment-specific completion."""
from alembic import op

revision = "tutor20270122_paths"
down_revision = "tutor20270121_gradebook"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE learning_paths (
        school_id uuid REFERENCES schools(id), id uuid, owner_id uuid NOT NULL REFERENCES users(id),
        room uuid NOT NULL REFERENCES classes(id), subject uuid NOT NULL REFERENCES subjects(id),
        title text NOT NULL, revision integer NOT NULL, published boolean NOT NULL,
        ordered boolean NOT NULL, steps uuid[] NOT NULL CHECK(cardinality(steps)>0),
        PRIMARY KEY(school_id,id))""")
    op.execute("CREATE INDEX path_course ON learning_paths(school_id,room,subject)")
    op.execute("""CREATE TABLE lesson_progress (
        school_id uuid, path uuid, placement uuid REFERENCES student_enrollments(id),
        lesson uuid REFERENCES lessons(id), completed_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY(school_id,path) REFERENCES learning_paths(school_id,id),
        PRIMARY KEY(school_id,path,placement,lesson))""")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    for table in ("learning_paths", "lesson_progress"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY path_read ON {table} FOR SELECT USING ({scope})")
        op.execute(f"CREATE POLICY path_add ON {table} FOR INSERT WITH CHECK ({scope})")
    op.execute(f"CREATE POLICY path_edit ON learning_paths FOR UPDATE USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE lesson_progress")
    op.execute("DROP TABLE learning_paths")
