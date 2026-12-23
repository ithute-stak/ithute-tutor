"""Keep the original letter with its school-scoped approval event."""
from alembic import op

revision = "tutor20270103_letters"
down_revision = "tutor20270102_tracking"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE admission_mail ADD COLUMN letter_pdf bytea
                  CHECK (letter_pdf IS NULL OR status='accepted')""")


def downgrade():
    op.execute("ALTER TABLE admission_mail DROP COLUMN letter_pdf")
