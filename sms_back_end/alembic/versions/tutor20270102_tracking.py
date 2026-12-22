"""Queue only committed status changes for consented school applications."""
from alembic import op

revision = "tutor20270102_tracking"
down_revision = "tutor20270101_intake_year"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE admission_mail (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        school_id uuid NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
        application_id uuid NOT NULL REFERENCES admission_applications(id) ON DELETE CASCADE,
        status text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        sent_at timestamptz)""")
    op.execute("CREATE INDEX admission_pending ON admission_mail(school_id,id) WHERE sent_at IS NULL")
    op.execute("ALTER TABLE admission_mail ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE admission_mail FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY tutor_workspace ON admission_mail USING ({scope}) WITH CHECK ({scope})")
    op.execute("""CREATE FUNCTION queue_admission_mail() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.intake->>'consent' = 'true' AND NEW.guardian_email IS NOT NULL
         AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM NEW.status) THEN
        INSERT INTO admission_mail(school_id,application_id,status)
        VALUES (NEW.school_id,NEW.id,NEW.status);
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER admission_status_changed AFTER INSERT OR UPDATE OF status
        ON admission_applications FOR EACH ROW EXECUTE FUNCTION queue_admission_mail()""")


def downgrade():
    op.execute("DROP TRIGGER admission_status_changed ON admission_applications")
    op.execute("DROP FUNCTION queue_admission_mail()")
    op.execute("DROP TABLE admission_mail")
