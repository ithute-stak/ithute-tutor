"""Keep the current registration review on the locked school row."""
from alembic import op

revision = "tutor20261228_review"
down_revision = "tutor20261227_local"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE schools ADD COLUMN IF NOT EXISTS registration_review json")


def downgrade():
    op.execute("ALTER TABLE schools DROP COLUMN registration_review")
