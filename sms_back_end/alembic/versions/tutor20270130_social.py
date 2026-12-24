"""Community channels inherit the existing group and membership RLS policies."""
from alembic import op

revision = "tutor20270130_social"
down_revision = "tutor20270129_community"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE study_network ADD features jsonb NOT NULL DEFAULT '{}'::jsonb")
    op.execute("ALTER TABLE study_members ADD seen timestamptz DEFAULT now()")
    op.execute("""ALTER TABLE study_entries
        ADD channel text NOT NULL DEFAULT 'post' CHECK(channel IN ('post','profile','story','chat','live','rich')),
        ADD details jsonb NOT NULL DEFAULT '{}'::jsonb, ADD expires timestamptz""")
    op.execute("""CREATE UNIQUE INDEX study_profile ON study_entries(author)
        WHERE channel='profile' AND NOT hidden""")
    op.execute("CREATE INDEX study_channels ON study_entries(gid,channel,created DESC) WHERE NOT hidden")
    op.execute("""ALTER TABLE study_marks DROP CONSTRAINT study_marks_kind_check,
        ADD CONSTRAINT study_marks_kind_check CHECK(kind IN ('like','save','report','reaction','vote')),
        ADD choice text, ADD marked timestamptz NOT NULL DEFAULT now()""")


def downgrade():
    op.execute("SET LOCAL row_security = off")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM study_entries WHERE channel!='post')
        OR EXISTS(SELECT FROM study_marks WHERE choice IS NOT NULL)
        OR EXISTS(SELECT FROM study_network WHERE features!='{}'::jsonb)
        THEN RAISE EXCEPTION 'Preserve community content before downgrade'; END IF; END $$""")
    op.execute("""ALTER TABLE study_marks DROP CONSTRAINT study_marks_kind_check,
        ADD CONSTRAINT study_marks_kind_check CHECK(kind IN ('like','save','report')),
        DROP choice, DROP marked""")
    op.execute("DROP INDEX study_channels")
    op.execute("DROP INDEX study_profile")
    op.execute("ALTER TABLE study_entries DROP channel, DROP details, DROP expires")
    op.execute("ALTER TABLE study_members DROP seen")
    op.execute("ALTER TABLE study_network DROP features")
