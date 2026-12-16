"""Add school tenant foundation; existing research records remain unchanged."""
from alembic import op

revision = "tutor20261216_tenants"
down_revision = "market20261213_staff_status"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE tutor_tenants (
            id uuid PRIMARY KEY,
            slug varchar(63) NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
            name varchar(200) NOT NULL CHECK (length(trim(name)) > 0),
            status varchar(16) NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'active', 'suspended')),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE tutor_tenant_memberships (
            tenant_id uuid NOT NULL REFERENCES tutor_tenants(id),
            email varchar(254) NOT NULL REFERENCES ithute_research_admins(email),
            role varchar(24) NOT NULL CHECK (role IN ('school_admin', 'staff')),
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, email)
        )
    """)
    op.execute("CREATE INDEX ix_tutor_membership_email ON tutor_tenant_memberships(email)")
    # The trusted backend must validate membership before setting this
    # transaction-local context. No tenant context means no visible rows.
    for table, key in (("tutor_tenants", "id"), ("tutor_tenant_memberships", "tenant_id")):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        predicate = f"{key} = NULLIF(current_setting('app.tutor_tenant_id', true), '')::uuid"
        op.execute(f"CREATE POLICY tenant_isolation ON {table} FOR ALL USING ({predicate}) WITH CHECK ({predicate})")


def downgrade():
    op.execute("DROP TABLE tutor_tenant_memberships")
    op.execute("DROP TABLE tutor_tenants")
