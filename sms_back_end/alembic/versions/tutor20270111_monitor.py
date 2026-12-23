"""Keep dated reminder transitions alongside each school-scoped guardian publication."""
from alembic import op

revision = "tutor20270111_monitor"
down_revision = "tutor20270110_auto_reminders"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE tutor_report_activity
        ADD COLUMN history jsonb NOT NULL DEFAULT '[]'::jsonb""")
    op.execute("""CREATE FUNCTION tutor_capture_reminder() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE kind text; outcome text; sequence_no integer;
    BEGIN
        IF TG_OP='INSERT' THEN
            IF NEW.state='queued' THEN kind := 'manual'; outcome := 'queued'; END IF;
        ELSIF NEW.auto_count>OLD.auto_count OR NEW.auto_status IS DISTINCT FROM OLD.auto_status THEN
            kind := 'automatic'; outcome := NEW.auto_status; sequence_no := NEW.auto_count;
        ELSIF NEW.state IS DISTINCT FROM OLD.state OR NEW.attempts>OLD.attempts THEN
            kind := 'manual';
            outcome := CASE WHEN NEW.state='queued' AND NEW.attempts>OLD.attempts
                            THEN 'retrying' ELSE NEW.state END;
            sequence_no := NEW.attempts;
        END IF;
        IF kind IS NOT NULL THEN
            NEW.history := NEW.history || jsonb_build_array(jsonb_build_object(
                'kind',kind,'status',outcome,'at',clock_timestamp(),'attempt',sequence_no));
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER tutor_capture_reminder BEFORE INSERT OR UPDATE
        ON tutor_report_activity FOR EACH ROW EXECUTE FUNCTION tutor_capture_reminder()""")


def downgrade():
    op.execute("DROP TRIGGER tutor_capture_reminder ON tutor_report_activity")
    op.execute("DROP FUNCTION tutor_capture_reminder()")
    op.execute("ALTER TABLE tutor_report_activity DROP COLUMN history")
