"""One invoice per departed stay, under the existing boarding RLS policies."""
from alembic import op

revision = "tutor20270201_rent"
down_revision = "tutor20270131_connections"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE fee_invoices ADD CONSTRAINT rent_owner UNIQUE(school_id,student_id,id)")
    op.execute("""ALTER TABLE boarding_stays
        ADD rent_invoice uuid UNIQUE,
        ADD FOREIGN KEY(school_id,student,rent_invoice) REFERENCES fee_invoices(school_id,student_id,id),
        ADD rent_error text,
        ADD rent_due numeric(12,2),
        ADD CONSTRAINT boarding_charge CHECK (
            (rent_invoice IS NULL AND rent_due IS NULL) OR
            (rent_invoice IS NOT NULL AND rent_due IS NOT NULL AND rent_due>0 AND status='departed'))""")


def downgrade():
    op.execute("SET LOCAL row_security = off")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM boarding_stays
        WHERE rent_invoice IS NOT NULL OR rent_error IS NOT NULL) THEN
        RAISE EXCEPTION 'Preserve rent links before downgrade'; END IF; END $$""")
    op.execute("ALTER TABLE boarding_stays DROP rent_invoice, DROP rent_error, DROP rent_due")
    op.execute("ALTER TABLE fee_invoices DROP CONSTRAINT rent_owner")
