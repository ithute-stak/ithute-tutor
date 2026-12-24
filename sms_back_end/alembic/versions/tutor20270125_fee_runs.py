"""Versioned billing decisions and replay-safe invoice batches."""
from alembic import op

revision = "tutor20270125_fee_runs"
down_revision = "tutor20270124_fee_drafts"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE fee_actions (
        school_id uuid REFERENCES schools(id), id uuid, seq bigint GENERATED ALWAYS AS IDENTITY,
        actor uuid NOT NULL REFERENCES users(id), kind text NOT NULL, placement uuid,
        request uuid, data jsonb NOT NULL, saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(school_id,id), UNIQUE(school_id,request))""")
    op.execute("CREATE INDEX fee_latest ON fee_actions(school_id,kind,placement,seq DESC)")
    op.execute("ALTER TABLE fee_actions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE fee_actions FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY fee_read ON fee_actions FOR SELECT USING ({scope})")
    op.execute(f"CREATE POLICY fee_append ON fee_actions FOR INSERT WITH CHECK ({scope})")
    op.execute("""ALTER TABLE fee_invoices ALTER COLUMN fee_plan_id DROP NOT NULL,
        ADD COLUMN IF NOT EXISTS assignment_id uuid,
        ADD CONSTRAINT fee_source CHECK ((fee_plan_id IS NULL) <> (assignment_id IS NULL)),
        ADD CONSTRAINT fee_assignment FOREIGN KEY(school_id,assignment_id) REFERENCES fee_actions(school_id,id),
        ADD CONSTRAINT fee_once UNIQUE(school_id,assignment_id,due_date)""")
    op.execute("ALTER TABLE fee_payment_allocations ADD COLUMN IF NOT EXISTS allocation_kind text")


def downgrade():
    # Reject a destructive downgrade if any posted plan still references its assignment.
    op.execute("ALTER TABLE fee_invoices ALTER COLUMN fee_plan_id SET NOT NULL")
    op.execute("ALTER TABLE fee_invoices DROP COLUMN assignment_id")
    op.execute("ALTER TABLE fee_payment_allocations DROP COLUMN allocation_kind")
    op.execute("DROP TABLE fee_actions")
