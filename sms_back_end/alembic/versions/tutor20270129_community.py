"""Opt-in directory. Only approved participants can read discussion content."""
from alembic import op

revision = "tutor20270129_community"
down_revision = "tutor20270128_boarding"
branch_labels = depends_on = None
tables = ("study_network", "study_groups", "study_members", "study_entries", "study_marks")


def upgrade():
    op.execute("""CREATE TABLE study_network (
        school_id uuid PRIMARY KEY REFERENCES schools(id), enabled boolean NOT NULL,
        exchange boolean NOT NULL, creation boolean NOT NULL, sharing boolean NOT NULL)""")
    op.execute("""CREATE TABLE study_groups (
        id uuid PRIMARY KEY, host uuid REFERENCES study_network NOT NULL, owner_id uuid NOT NULL,
        title text NOT NULL, topic text NOT NULL, public boolean NOT NULL,
        closed boolean DEFAULT false NOT NULL, created timestamptz DEFAULT now())""")
    op.execute("CREATE UNIQUE INDEX study_names ON study_groups(host,lower(title)) WHERE NOT closed")
    op.execute("""CREATE TABLE study_members (
        gid uuid REFERENCES study_groups, id uuid UNIQUE NOT NULL, school_id uuid REFERENCES study_network,
        actor uuid, alias text NOT NULL, state text NOT NULL CHECK(state IN ('pending','joined','blocked','left')),
        PRIMARY KEY(gid,school_id,actor), UNIQUE(gid,id))""")
    op.execute("""CREATE TABLE study_entries (
        gid uuid, id uuid PRIMARY KEY, author uuid NOT NULL, body text NOT NULL,
        parent uuid, source uuid, created timestamptz DEFAULT clock_timestamp() NOT NULL,
        hidden boolean NOT NULL DEFAULT false, UNIQUE(gid,id),
        FOREIGN KEY(gid,author) REFERENCES study_members(gid,id),
        FOREIGN KEY(gid,parent) REFERENCES study_entries(gid,id),
        FOREIGN KEY(gid,source) REFERENCES study_entries(gid,id),
        CHECK (parent IS NULL OR source IS NULL))""")
    op.execute("CREATE INDEX study_stream ON study_entries(gid,created DESC)")
    op.execute("CREATE INDEX study_replies ON study_entries(parent)")
    op.execute("""CREATE TABLE study_marks (
        gid uuid, entry uuid, member uuid, kind text CHECK(kind IN ('like','save','report')),
        PRIMARY KEY(entry,kind,member), FOREIGN KEY(gid,entry) REFERENCES study_entries(gid,id),
        FOREIGN KEY(gid,member) REFERENCES study_members(gid,id))""")
    sid = "nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    uid = "nullif(current_setting('app.tutor_actor',true),'')::uuid"
    admin = "(current_setting('app.tutor_community',true)='moderator')"
    active = f"""(current_setting('app.tutor_community',true) IN ('moderator','learner')
        AND current_setting('app.tutor_community_scope',true)=concat({sid},'/',{uid}))"""
    for name in tables:
        op.execute(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY")

    def policy(name, read, write):
        op.execute(f"CREATE POLICY directory ON {name} FOR SELECT USING ({active} AND ({read}))")
        op.execute(f"CREATE POLICY changes ON {name} USING ({active} AND ({write})) WITH CHECK ({active} AND ({write}))")

    policy("study_network", f"school_id={sid} OR (enabled AND exchange)", f"school_id={sid} AND {admin}")
    network = f"""public AND EXISTS(SELECT FROM study_network WHERE school_id=host AND enabled AND exchange)
        AND EXISTS(SELECT FROM study_network WHERE school_id={sid} AND enabled AND exchange)"""
    policy("study_groups", f"host={sid} OR (NOT closed AND {network})",
           f"host={sid} AND (owner_id={uid} OR {admin})")
    host_admin = f"(g.host={sid} AND {admin})"
    visible = "EXISTS(SELECT FROM study_groups g WHERE g.id=gid AND NOT g.closed)"
    member = f"""EXISTS(SELECT FROM study_groups g WHERE g.id=gid AND NOT g.closed
        AND ((actor={uid} AND school_id={sid}) OR {host_admin} OR (g.host={sid} AND g.owner_id={uid})))"""
    policy("study_members", visible, member)
    audience = f"""EXISTS(SELECT FROM study_groups g WHERE g.id=gid AND NOT g.closed AND
        ({host_admin} OR EXISTS(SELECT FROM study_members m WHERE m.gid=g.id AND m.actor={uid}
            AND m.school_id={sid} AND m.state='joined')))"""
    policy("study_entries", audience, audience)
    policy("study_marks", audience, audience)


def downgrade():
    op.execute("SET LOCAL row_security = off")
    for name in reversed(tables):
        op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT FROM {name}) THEN
            RAISE EXCEPTION 'Preserve study community data first'; END IF; END $$""")
        op.execute(f"DROP TABLE {name}")
