"""Manual subscription billing, independent of school fee collections."""
from alembic import op

revision = "tutor20261226_invoices"
down_revision = "tutor20261225_family"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE tutor_subscription_invoices (
            id uuid PRIMARY KEY, school_id uuid NOT NULL REFERENCES schools(id),
            package text NOT NULL, version integer NOT NULL, currency text NOT NULL,
            amount numeric(14,2) NOT NULL CHECK(amount>0),
            starts date NOT NULL, ends date NOT NULL, due date NOT NULL,
            CHECK(starts<=ends), created_at timestamptz NOT NULL DEFAULT now(),
            status text NOT NULL DEFAULT 'open' CHECK(status IN ('open','paid','void')),
            resolution text, resolved_at timestamptz,
            CHECK((status='open')=(resolved_at IS NULL)),
            CHECK((status='open')=(resolution IS NULL))
        );
        CREATE INDEX tutor_school_invoice_dates ON tutor_subscription_invoices(school_id,starts,ends);
        CREATE UNIQUE INDEX tutor_subscription_receipt ON tutor_subscription_invoices(school_id,lower(resolution))
            WHERE status='paid';
        ALTER TABLE tutor_subscription_invoices ENABLE ROW LEVEL SECURITY;
        ALTER TABLE tutor_subscription_invoices FORCE ROW LEVEL SECURITY;
        CREATE POLICY school_scope ON tutor_subscription_invoices
        USING (school_id=nullif(current_setting('app.tutor_school_id',true),'')::uuid)
    """)


def downgrade():
    raise RuntimeError("Restore the backup to preserve invoice history.")
