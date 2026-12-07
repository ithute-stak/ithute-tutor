"""Research administrator credentials and sessions."""
from alembic import op
revision = "market20261207_admin"
down_revision = "market20261207_sites"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("""CREATE TABLE ithute_research_admins (
      email varchar(254) PRIMARY KEY, password_hash varchar(255) NOT NULL,
      must_change boolean NOT NULL DEFAULT true)""")
    op.execute("""CREATE TABLE ithute_research_admin_sessions (
      token_hash char(64) PRIMARY KEY, email varchar(254) NOT NULL REFERENCES ithute_research_admins(email) ON DELETE CASCADE,
      expires_at timestamptz NOT NULL)""")
    op.execute("CREATE INDEX ix_research_admin_sessions_email ON ithute_research_admin_sessions(email)")

def downgrade():
    op.execute("DROP TABLE ithute_research_admin_sessions")
    op.execute("DROP TABLE ithute_research_admins")
