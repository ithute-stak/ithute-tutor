"""Participant-only messages and calls. Shared attachments follow group membership."""
from alembic import op

revision = "tutor20270131_connections"
down_revision = "tutor20270130_social"
branch_labels = depends_on = None
tables = ("study_contacts", "study_private", "study_devices", "study_files")


def upgrade():
    pair = """school_id uuid REFERENCES schools NOT NULL, gid uuid NOT NULL,
        sender uuid NOT NULL, recipient uuid NOT NULL, CHECK(sender<>recipient),
        FOREIGN KEY(gid,sender) REFERENCES study_members(gid,id),
        FOREIGN KEY(gid,recipient) REFERENCES study_members(gid,id)"""
    op.execute(f"""CREATE TABLE study_contacts ({pair},
        consent boolean NOT NULL DEFAULT false, status text CHECK(status IN ('follow','block')) NOT NULL, PRIMARY KEY(gid,sender,recipient))""")
    op.execute(f"""CREATE TABLE study_private ({pair}, id uuid PRIMARY KEY,
        kind text NOT NULL CHECK(kind IN ('message','voice','video')), body text NOT NULL,
        created timestamptz DEFAULT clock_timestamp(), expires timestamptz,
        state text NOT NULL DEFAULT 'invited', offer text, answer text,
        reported boolean NOT NULL DEFAULT false)""")
    op.execute("CREATE INDEX study_pair ON study_private(gid,sender,recipient,created DESC)")
    op.execute("""CREATE TABLE study_devices (school_id uuid REFERENCES schools NOT NULL,
        actor uuid NOT NULL, endpoint text NOT NULL, keys jsonb NOT NULL, PRIMARY KEY(school_id,actor,endpoint))""")
    op.execute("""CREATE TABLE study_files(gid uuid, entry uuid PRIMARY KEY,
        FOREIGN KEY(gid,entry) REFERENCES study_entries(gid,id),
        kind text NOT NULL CHECK(kind IN ('pdf','video')), payload bytea NOT NULL)""")
    sid = "nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    uid = "nullif(current_setting('app.tutor_actor',true),'')::uuid"
    active = f"current_setting('app.tutor_community_scope',true)=concat({sid},'/',{uid})"
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    for table in tables[:2]:
        peer = f"""EXISTS(SELECT FROM study_members m WHERE m.gid={table}.gid
          AND m.school_id={sid} AND m.actor={uid} AND m.id IN (sender,recipient) AND m.state='joined')"""
        if table == "study_private":
            peer = f"({peer} OR (reported AND current_setting('app.tutor_community',true)='moderator'))"
        op.execute(f"CREATE POLICY participants ON {table} USING ({active} AND school_id={sid} AND {peer})")
    op.execute(f"""CREATE POLICY device ON study_devices USING ({active} AND school_id={sid}
        AND (actor={uid} OR actor=nullif(current_setting('app.tutor_push_target',true),'')::uuid))
        WITH CHECK ({active} AND school_id={sid} AND actor={uid})""")
    op.execute("""CREATE POLICY files ON study_files USING (EXISTS
        (SELECT FROM study_entries e WHERE e.id=entry AND NOT e.hidden AND e.channel='rich'))""")


def downgrade():
    op.execute("SET LOCAL row_security = off")
    for table in reversed(tables):
        op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT FROM {table}) THEN
            RAISE EXCEPTION 'Preserve community records first'; END IF; END $$""")
        op.execute(f"DROP TABLE {table}")
