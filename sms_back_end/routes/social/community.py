"""Moderated learning groups. Never broadcast group activity on the legacy feed."""
from . import features as social
from secrets import token_hex
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import StudentEnrollment
from database.session import get_db, transfer_scope
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/community", tags=["Study groups"])
access = require_school_roles("student", "prefect", "school_admin")
admin = require_school_roles("school_admin")


class Settings(BaseModel):
    school_id: UUID
    features: social.Features = Field(default_factory=social.Features)
    enabled: bool = False
    exchange: bool = False
    creation: bool = True
    sharing: bool = True


class Command(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    school_id: UUID
    action: Literal["create", "join", "leave", "approve", "block", "close", "post",
                    "comment", "like", "save", "share", "report", "remove", "dismiss", "vote", "react", "seen", "end"]
    channel: social.Channel = "post"
    details: social.Details = Field(default_factory=social.Details)
    choice: str = Field("", max_length=65)
    gid: UUID | None = None
    target: UUID | None = None
    title: str = Field(default="", max_length=72)
    topic: str = Field(default="", max_length=50)
    public: bool = False
    body: str = Field(default="", max_length=3000)


def check(condition, detail="Unavailable", status=403):
    if not condition:
        raise HTTPException(status, detail)


def scope(db, ctx, school):
    check(ctx.school_id == school, "School changed", 409)
    manage = ctx.is_platform_admin or ctx.role == "school_admin"
    if not manage:
        check(ctx.role in ("student", "prefect") and db.query(StudentEnrollment).filter_by(
            school_id=school, student_id=ctx.user_id, is_current=True, status="active").first(),
            "Active enrolment required")
    transfer_scope(db, community_scope=f"{school}/{ctx.user_id}", community="moderator" if manage else "learner")
    return dict(sid=school, uid=ctx.user_id, manage=manage)


def rules(db, args):
    row = db.execute(text("SELECT * FROM study_network WHERE school_id=:sid"), args).mappings().first()
    return Settings(**row) if row else Settings(school_id=args["sid"])


@router.put("/settings")
def configure(cmd: Settings, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    check(scope(db, ctx, cmd.school_id)["manage"])
    db.execute(text("""INSERT INTO study_network(school_id,enabled,exchange,creation,sharing,features)
        VALUES (:school_id,:enabled,:exchange,:creation,:sharing,CAST(:features AS jsonb))
        ON CONFLICT(school_id) DO UPDATE SET enabled=:enabled,exchange=:exchange,
        creation=:creation,sharing=:sharing,features=EXCLUDED.features"""),
        dict(cmd.model_dump(),features=cmd.features.model_dump_json()))
    db.commit()
    return cmd


# Directory names and topics are discoverable. No student identifiers are returned.
directory = """
    SELECT n.features AS host_features,g.id,g.title,g.topic,g.public,m.state,m.alias,m.id AS me,
        g.host=:sid AND g.owner_id=:uid AS owner,
        (SELECT count(*) FROM study_members x WHERE x.gid=g.id AND x.state='joined') AS members,
        n.sharing AND :sharing AS shareable
    FROM study_groups g JOIN study_network n ON n.school_id=g.host
    LEFT JOIN study_members m ON m.gid=g.id AND m.actor=:uid AND m.school_id=:sid
    WHERE NOT g.closed AND ((:manage AND g.host=:sid) OR
        (NOT :manage AND n.enabled AND
        ((NOT g.public AND g.host=:sid) OR (g.public AND :exchange AND n.exchange))))
"""


@router.get("")
def timeline(school: UUID, response: Response, gid: UUID | None = None, saved: bool = False,
             view: Literal["feed","story","chat","live","profile","discover","recommended"] = "feed",
             search: str = "", reports: bool = False, offset: int = Query(0, ge=0), db: Session = Depends(get_db), ctx: SchoolContext = Depends(access)):
    response.headers["Cache-Control"] = "private, no-store"
    args = scope(db, ctx, school)
    policy = rules(db, args)
    manage = args["manage"]
    result = dict(manage=manage, policy=policy, groups=[], posts=[], requests=[], more=False)
    if not policy.enabled and not manage:
        return result
    args.update(exchange=policy.exchange, sharing=policy.sharing, offset=offset, saved=saved, reports=reports and manage)
    groups = db.execute(text(directory + " ORDER BY g.created DESC,g.id"), args).mappings().all()
    eligible, owners = [], []
    for g in groups:
        if gid and gid != g["id"]:
            continue
        if manage or g["state"] == "joined":
            eligible.append(g["id"])
        if manage or (g["owner"] and g["state"] == "joined"):
            owners.append(g["id"])
    for row in groups:
        group = dict(row)
        group.pop("me")
        group["features"] = social.effective(policy.features, group.pop("host_features"))
        result["groups"].append(group)
    args.update(ids=eligible, owners=owners)
    if owners:
        result["requests"] = db.execute(text("""SELECT gid,id,alias FROM study_members
            WHERE gid=ANY(:owners) AND state='pending'"""), args).mappings().all()
    if not eligible:
        return result
    permissions = social.channels(db,args,result["groups"],eligible,view,search[:100])
    rows = db.execute(text("""
        SELECT e.id,e.gid,e.channel,e.details,e.expires,e.body,e.created,e.source,a.alias,a.id AS profile,
            a.actor=:uid AND a.school_id=:sid AS mine, s.body AS original,sa.alias AS credit,
            (SELECT count(*) FROM study_marks WHERE entry=e.id AND kind='like') AS likes,
            (SELECT count(*) FROM study_entries WHERE source=e.id AND NOT hidden) AS shares,
            EXISTS(SELECT FROM study_marks WHERE entry=e.id AND kind='like' AND member=m.id) AS liked,
            EXISTS(SELECT FROM study_marks WHERE entry=e.id AND kind='save' AND member=m.id) AS saved,
            EXISTS(SELECT FROM study_marks WHERE entry=e.id AND kind='report'
                AND (member=m.id OR :manage)) AS reported
        FROM study_entries e JOIN study_members a ON a.id=e.author
        LEFT JOIN study_members m ON m.gid=e.gid AND m.actor=:uid AND m.school_id=:sid
        LEFT JOIN study_entries s ON s.id=e.source LEFT JOIN study_members sa ON sa.id=s.author
        WHERE e.gid=ANY(:ids) AND e.parent IS NULL AND NOT e.hidden AND (e.source IS NULL OR NOT s.hidden)
            """ + social.visibility + """
            AND (NOT :saved OR EXISTS(SELECT FROM study_marks WHERE entry=e.id AND kind='save' AND member=m.id))
            AND (NOT :reports OR EXISTS(SELECT FROM study_marks flag JOIN study_entries item ON item.id=flag.entry
                WHERE flag.kind='report' AND NOT item.hidden AND (item.id=e.id OR item.parent=e.id)))
        ORDER BY CASE WHEN :view='recommended' THEN
            (CASE WHEN e.gid=ANY(:following_ids) AND EXISTS (SELECT FROM study_contacts c
              WHERE c.sender=m.id AND c.recipient=e.author AND c.status='follow') THEN 1 ELSE 0 END)
            + (SELECT count(*) FROM study_marks pref WHERE pref.member=m.id AND pref.kind IN ('like','save'))
            END DESC,
            CASE WHEN :view='discover' THEN
            (SELECT count(*) FROM study_marks WHERE entry=e.id AND kind IN ('like','reaction')) END DESC,
            e.created DESC,e.id LIMIT 21 OFFSET :offset"""), args).mappings().all()
    result["more"] = len(rows) > 20
    posts = {row.id: dict(row, comments=[]) for row in rows[:20]}
    if posts:
        args["posts"] = list(posts)
        social.annotate(db,args,posts,permissions)
        for post in posts.values():
            if post["channel"] == "profile" and not manage and not permissions[post["gid"]]["photos"]:
                post["details"].pop("image",None)
        comments = db.execute(text("""SELECT e.id,e.parent,e.body,e.created,e.details,a.alias,a.id AS profile,
            a.actor=:uid AND a.school_id=:sid AS mine,
            EXISTS(SELECT FROM study_marks r JOIN study_members x ON x.id=r.member
                WHERE r.entry=e.id AND r.kind='report' AND (:manage OR (x.actor=:uid AND x.school_id=:sid))) AS reported
            FROM study_entries e JOIN study_members a ON a.id=e.author
            WHERE e.parent=ANY(:posts) AND NOT e.hidden ORDER BY e.created,e.id"""), args).mappings()
        for row in comments:
            parent = posts[row.parent]
            if manage or not row.details.get("stroke") or permissions[parent["gid"]]["boards"]:
                parent["comments"].append(dict(row))
    result["posts"] = list(posts.values())
    return result


@router.post("")
def change(cmd: Command, db: Session = Depends(get_db), ctx: SchoolContext = Depends(access)):
    args = scope(db, ctx, cmd.school_id)
    policy = rules(db, args)
    manage, action = args["manage"], cmd.action
    check(policy.enabled or manage, "Community disabled")
    check(not manage or action in ("close", "remove", "dismiss", "block"))
    gid = uuid4() if action == "create" else cmd.gid
    check(gid, "Choose a group", 422)
    args.update(gid=gid, target=cmd.target, body=cmd.body, title=cmd.title, topic=cmd.topic,
                public=cmd.public, mid=uuid4(), exchange=policy.exchange, sharing=policy.sharing)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:gid AS text), 0))"), args)
    if action == "create":
        check(policy.creation and (not cmd.public or policy.exchange), "Group creation restricted")
        check(cmd.title and cmd.topic, "Enter a group name and subject", 422)
        check(db.scalar(text("""INSERT INTO study_groups(id,host,owner_id,title,topic,public)
            VALUES (:gid,:sid,:uid,:title,:topic,:public) ON CONFLICT DO NOTHING RETURNING id"""), args),
            "That group name is already in use", 409)
    group = db.execute(text(directory + " AND g.id=:gid"), args).first()
    check(group, "Group unavailable", 404)
    features = social.effective(policy.features,group.host_features)
    if action in ("create", "join"):
        check(group.state in (None, "left"), "Already joined or restricted", 409)
        args.update(alias="Learner " + token_hex(4).upper(),
                    state="joined" if group.public or group.owner else "pending")
        db.execute(text("""INSERT INTO study_members(gid,id,school_id,actor,alias,state)
            VALUES (:gid,:mid,:sid,:uid,:alias,:state) ON CONFLICT(gid,school_id,actor) DO UPDATE SET state=:state,seen=now()"""), args)
    elif action in ("approve", "block"):
        check(manage or (group.owner and group.state == "joined"))
        check(action != "approve" or group.owner)
        args["state"] = "joined" if action == "approve" else "blocked"
        check(db.scalar(text("""UPDATE study_members SET state=:state WHERE gid=:gid AND id=:target
            AND NOT (school_id=:sid AND actor=:uid) AND (state='pending' OR :state='blocked')
            RETURNING id"""), args), "Member unavailable", 404)
    elif action == "close":
        check(manage or (group.owner and group.state == "joined"))
        db.execute(text("UPDATE study_groups SET closed=true WHERE id=:gid"), args)
    elif action == "seen":
        check(group.state == "joined" and features["notifications"])
        db.execute(text("UPDATE study_members SET seen=clock_timestamp() WHERE id=:me"), dict(args,me=group.me))
    elif action == "leave":
        check(not group.owner and group.state in ("joined", "pending"))
        db.execute(text("UPDATE study_contacts SET consent=false WHERE sender=:me OR recipient=:me"),
                   dict(args,me=group.me))
        db.execute(text("""UPDATE study_private SET state='ended',offer=NULL,answer=NULL
            WHERE (sender=:me OR recipient=:me) AND kind!='message'"""),dict(args,me=group.me))
        # Preserve attribution on past discussions, including after rejoining.
        db.execute(text("UPDATE study_members SET state='left' WHERE id=:me"), dict(args, me=group.me))
    else:
        check(manage or group.state == "joined", "Join this group first")
        args.update(me=group.me, key=uuid4(), kind=action)
        if action != "post":
            target = db.execute(text("""SELECT e.* FROM study_entries e
                WHERE e.gid=:gid AND e.id=:target AND NOT e.hidden
                AND NOT EXISTS(SELECT FROM study_entries t WHERE t.id IN (e.parent,e.source) AND t.hidden)
                """), args).first()
            check(target, "Discussion unavailable", 404)
            check(not target.parent or action in ("remove", "report", "dismiss"))
            if not manage:
                check(target.channel == "post" or features.get(target.channel))
                check(db.scalar(text("""SELECT NOT EXISTS(SELECT FROM study_entries WHERE
                    (id=:target OR id=:parent) AND expires<=clock_timestamp())"""),
                    dict(args,parent=target.parent)), "This activity has ended")
                if target.parent:
                    parent = db.scalar(text("SELECT channel FROM study_entries WHERE id=:parent"),dict(parent=target.parent))
                    check(parent == "post" or features.get(parent))
        if action == "post" and cmd.channel != "post":
            social.publish(db,args,cmd,features,group.owner)
        elif action == "end":
            check(target.channel == "live" and group.owner)
            db.execute(text("UPDATE study_entries SET expires=clock_timestamp() WHERE id=:target"), args)
        elif action in ("react","vote"):
            social.choose(db,args,cmd,target,features)
        elif action in ("post", "comment", "share"):
            check(action != "comment" or target.channel not in ("chat","profile","story"))
            check(action != "share" or target.channel == "post")
            check(cmd.body or action == "share", "Write something first", 422)
            check(action != "share" or (group.shareable and not target.source), "Sharing unavailable")
            args.update(parent=cmd.target if action == "comment" else None,
                        source=cmd.target if action == "share" else None)
            db.execute(text("""INSERT INTO study_entries(gid,id,author,body,parent,source)
                VALUES (:gid,:key,:me,:body,:parent,:source)"""), args)
        elif action == "remove":
            check(manage or group.owner or target.author == group.me)
            db.execute(text("UPDATE study_entries SET hidden=true WHERE id=:target"), args)
        elif action == "dismiss":
            check(manage)
            db.execute(text("DELETE FROM study_marks WHERE entry=:target AND kind='report'"), args)
        else:
            check(action != "save" or target.channel in ("post","rich"))
            if action == "report" or not db.scalar(text("""DELETE FROM study_marks
                    WHERE entry=:target AND kind=:kind AND member=:me RETURNING member"""), args):
                db.execute(text("""INSERT INTO study_marks(gid,entry,member,kind) VALUES (:gid,:target,:me,:kind)
                    ON CONFLICT DO NOTHING"""), args)
    db.commit()
    return dict(gid=gid)
