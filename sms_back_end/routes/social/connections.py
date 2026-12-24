"""Private contacts are opt-in within one private group. No identifiers leave the group."""
import base64
import json
import hmac
import time
import os
from datetime import timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db, transfer_scope
from utils.school_context import SchoolContext
from .community import access, admin, check, directory, scope, rules
from .features import effective

router = APIRouter(prefix="/community", tags=["Community connections"])


def infrastructure(school):
    return json.loads(os.getenv("TUTOR_COMMUNITY_SERVICES", "{}")).get(str(school), {})


def group_access(db, ctx, school, gid, write=False, moderate=False):
    args = scope(db,ctx,school)
    policy = rules(db,args)
    check((moderate and args["manage"]) or (policy.enabled and not args["manage"]))
    args.update(gid=gid, exchange=policy.exchange, sharing=policy.sharing)
    if write:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:gid AS text),0))"),args)
    group = db.execute(text(directory+" AND g.id=:gid"),args).first()
    check(group and (group.state=="joined" or args["manage"]), "Group unavailable",404)
    args.update(me=group.me)
    return args,group,effective(policy.features,group.host_features)


def people(db,args):
    return db.execute(text("""SELECT m.id,m.alias,m.actor,
        coalesce(c.status='follow',false) AS following,coalesce(c.status='block',false) AS blocked,
        coalesce(c.consent,false) AS consent,coalesce(d.consent AND c.consent
          AND c.status='follow' AND d.status='follow',false) AS mutual
        FROM study_members m
        JOIN school_memberships sm ON sm.school_id=:sid AND sm.user_id=m.actor
            AND sm.is_active AND sm.role IN ('student','prefect')
        LEFT JOIN study_contacts c ON c.sender=:me AND c.recipient=m.id
        LEFT JOIN study_contacts d ON d.sender=m.id AND d.recipient=:me
        WHERE m.gid=:gid AND m.school_id=:sid AND m.state='joined' AND m.id<>:me
        AND EXISTS(SELECT FROM student_enrollments e WHERE e.school_id=:sid AND e.student_id=m.actor
            AND e.is_current AND e.status='active') ORDER BY m.alias"""),args).mappings().all()


def relay(sid, minutes=60):
    turn = infrastructure(sid).get("turn",{})
    if not str(turn.get("urls","")).startswith(("turn:","turns:")) or not turn.get("secret"):
        return None
    # Short-lived TURN REST credentials. The deployment secret never leaves the server.
    username = f"{int(time.time())+(minutes+2)*60}:{uuid4().hex}"
    credential = base64.b64encode(hmac.digest(turn["secret"].encode(),username.encode(),"sha1")).decode()
    return dict(urls=turn["urls"],username=username,credential=credential)


pair = "((sender=:me AND recipient=:peer) OR (sender=:peer AND recipient=:me))"
call_flags = {"voice":"voice","video":"video_calls"}


@router.get("/contacts")
def contacts(school:UUID, gid:UUID, response:Response, peer:UUID|None=None,
             db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    response.headers["Cache-Control"]="private, no-store"
    args,g,flags = group_access(db,ctx,school,gid)
    check(not g.public and flags["following"])
    members = [dict(row) for row in people(db,args)]
    for m in members:
        m.pop("actor")
    allowed = [m["id"] for m in members if m["mutual"]]
    result = dict(members=members,messages=[],calls=[],relay=None)
    if not flags["private"] or not allowed:
        return result
    args.update(peer=peer,allowed=allowed)
    if peer in allowed:
        messages = db.execute(text(f"""SELECT id,sender=:me AS mine,body,created,reported
            FROM study_private WHERE gid=:gid AND kind='message' AND {pair}
            ORDER BY created DESC LIMIT 60"""),args).mappings().all()
        result["messages"]=list(reversed(messages))
    turn = relay(school,flags["call_minutes"])
    if turn and (flags["voice"] or flags["video_calls"]):
        calls=db.execute(text("""SELECT id,kind,state,expires,sender=:me AS mine,
            CASE WHEN sender=:me THEN recipient ELSE sender END AS peer,offer,answer
            FROM study_private WHERE gid=:gid AND kind IN ('voice','video')
            AND state!='ended' AND expires>clock_timestamp() AND
            ((sender=:me AND recipient=ANY(:allowed)) OR (recipient=:me AND sender=ANY(:allowed)))"""),args)
        for item in calls.mappings():
            if flags[call_flags[item["kind"]]]:
                result["calls"].append(dict(item))
                if item["state"]=="accepted" and item["peer"]==peer:
                    result["relay"]=turn
    result["configured"]=bool(turn)
    return result


class Contact(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True,extra="forbid")
    school_id:UUID
    gid:UUID
    peer:UUID
    action:Literal["follow","unfollow","block","unblock","consent","revoke","message","report",
                   "voice","video","accept","end","offer","answer"]
    item:UUID|None=None
    body:str=Field("",max_length=1500)
    sdp:str=Field("",max_length=32000)


def signal_valid(value,kind):
    lines=value.splitlines()
    candidates=[line for line in lines if line.startswith("a=candidate:")]
    media=[line.split()[0] for line in lines if line.startswith("m=")]
    return bool(lines and lines[0]=="v=0" and candidates and
                all(" typ relay" in line for line in candidates) and
                sorted(media)==(["m=audio"] if kind=="voice" else ["m=audio","m=video"]))


@router.post("/contacts")
def contact(cmd:Contact, tasks:BackgroundTasks, db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    args,g,flags=group_access(db,ctx,cmd.school_id,cmd.gid,True)
    check(not g.public and flags["following"])
    peer=next((p for p in people(db,args) if p.id==cmd.peer),None)
    check(peer,"Contact unavailable",404)
    a=cmd.action
    args.update(peer=cmd.peer,body=cmd.body,item=cmd.item,key=uuid4(),kind=a)
    if a in ("message","voice","video"):
        check(db.scalar(text("""SELECT count(*) FROM study_private WHERE sender=:me
            AND created>clock_timestamp()-interval '1 minute' AND kind=:kind"""),args)
            < (30 if a=="message" else 3),"Please wait before sending again",429)
    if a in ("follow","block"):
        check(a=="block" or not peer.blocked)
        db.execute(text("""INSERT INTO study_contacts(school_id,gid,sender,recipient,status)
            VALUES(:sid,:gid,:me,:peer,:kind) ON CONFLICT(gid,sender,recipient)
            DO UPDATE SET status=:kind,consent=false"""),args)
    elif a in ("unfollow","unblock"):
        check((a=="unblock")==peer.blocked)
        db.execute(text("DELETE FROM study_contacts WHERE sender=:me AND recipient=:peer"),args)
    elif a in ("consent","revoke"):
        check(peer.following and (flags["private"] or a=="revoke"))
        db.execute(text("UPDATE study_contacts SET consent=:yes WHERE sender=:me AND recipient=:peer"),
                   dict(args,yes=a=="consent"))
    elif a=="report":
        check(db.scalar(text("""UPDATE study_private SET reported=true WHERE id=:item AND gid=:gid
            AND sender=:peer AND recipient=:me RETURNING id"""),args))
    else:
        check(flags["private"] and peer.mutual,"Both learners must follow and allow contact")
        if a=="message":
            check(cmd.body,"Write a message",422)
            db.execute(text("""INSERT INTO study_private(school_id,gid,sender,recipient,id,kind,body)
                VALUES(:sid,:gid,:me,:peer,:key,'message',:body)"""),args)
        elif a in call_flags:
            check(flags[call_flags[a]] and relay(cmd.school_id),"School call relay unavailable")
            check(not db.scalar(text(f"""SELECT 1 FROM study_private WHERE gid=:gid AND {pair}
                AND kind!='message' AND state!='ended' AND expires>clock_timestamp()"""),args),
                "A call already exists",409)
            db.execute(text("""INSERT INTO study_private(school_id,gid,sender,recipient,id,kind,body,expires)
                VALUES(:sid,:gid,:me,:peer,:key,:kind,'',clock_timestamp()+interval '60 seconds')"""),args)
        else:
            call=db.execute(text(f"""SELECT kind,state,sender=:me AS mine,offer,answer FROM study_private
                WHERE gid=:gid AND {pair} AND id=:item AND kind!='message'
                AND expires>clock_timestamp() AND state!='ended'"""),args).first()
            check(call and flags[call_flags[call.kind]] and relay(cmd.school_id),"Call unavailable")
            if a=="accept":
                check(not call.mine and call.state=="invited")
                db.execute(text("""UPDATE study_private SET state='accepted',expires=clock_timestamp()+:duration
                    WHERE id=:item"""),dict(args,duration=timedelta(minutes=flags["call_minutes"])))
            elif a=="end":
                db.execute(text("UPDATE study_private SET state='ended',offer=NULL,answer=NULL WHERE id=:item"),args)
            else:
                check(call.state=="accepted" and ((a=="offer" and call.mine and not call.offer)
                      or (a=="answer" and not call.mine and call.offer and not call.answer)))
                check(signal_valid(cmd.sdp,call.kind),"A relay-only call is required",422)
                db.execute(text(f"UPDATE study_private SET {a}=:sdp WHERE id=:item"),dict(args,sdp=cmd.sdp+"\r\n"))
        if a in ("message","voice","video") and flags["push"]:
            enqueue(db,args,peer.actor,tasks)
    if a in ("block","unfollow","revoke","follow"):
        db.execute(text(f"""UPDATE study_private SET state='ended',offer=NULL,answer=NULL
            WHERE gid=:gid AND {pair} AND kind!='message' AND state!='ended'"""),args)
    db.commit()
    return {"ok":True}


@router.get("/safety")
def safety(school:UUID,response:Response,db:Session=Depends(get_db),ctx:SchoolContext=Depends(admin)):
    response.headers["Cache-Control"]="private, no-store"
    args=scope(db,ctx,school)
    check(args["manage"])
    return db.execute(text("""SELECT p.id,p.kind,p.body,p.created,m.alias,g.title
        FROM study_private p JOIN study_groups g ON g.id=p.gid LEFT JOIN study_members m ON m.id=p.sender
        WHERE p.school_id=:sid AND reported ORDER BY p.created DESC"""),args).mappings().all()


def provider(school):
    config=infrastructure(school).get("push",{})
    return config if all(config.get(k) for k in ("public","private","subject","hosts")) else {}


def trusted(endpoint,config):
    try:
        url=urlsplit(endpoint)
        return bool(config and url.scheme=="https" and url.hostname in config["hosts"]
                    and not url.username and not url.password and not url.fragment and url.port in (None,443))
    except ValueError:
        return False


def deliver(subscription,config):
    from pywebpush import webpush
    from requests import Session

    class Direct(Session):
        def request(self,*args,**kwargs):
            kwargs["allow_redirects"]=False
            return super().request(*args,**kwargs)

    if not trusted(subscription["endpoint"],config):
        return
    try:
        with Direct() as client:
            webpush(subscription_info=subscription, data="update", vapid_private_key=config["private"],
                    vapid_claims={"sub":config["subject"]},ttl=60,timeout=5,requests_session=client)
    except Exception:
        # Keep delivery failure separate from committed messages. Never log endpoint keys.
        import logging
        logging.getLogger(__name__).warning("Community push delivery failed")


def enqueue(db,args,actor,tasks):
    config=provider(args["sid"])
    if config:
        transfer_scope(db,push_target=actor)
        for device in db.execute(text("""SELECT endpoint,keys FROM study_devices
                WHERE school_id=:sid AND actor=:actor LIMIT 5"""), dict(args,actor=actor)):
            tasks.add_task(deliver,dict(device._mapping),config)


class Device(BaseModel):
    school_id:UUID
    endpoint:str=Field(min_length=8,max_length=1800)
    auth:str=Field("",max_length=40)
    p256dh:str=Field("",max_length=120)
    remove:bool=False


@router.get("/devices")
def device_key(school:UUID,db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    args=scope(db,ctx,school)
    policy=rules(db,args)
    check(policy.enabled and policy.features.push and not args["manage"])
    return dict(key=provider(school).get("public"))


@router.post("/devices")
def device(cmd:Device,db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    args=scope(db,ctx,cmd.school_id)
    check(not args["manage"])
    args.update(endpoint=cmd.endpoint)
    if cmd.remove:
        db.execute(text("DELETE FROM study_devices WHERE school_id=:sid AND actor=:uid AND endpoint=:endpoint"),args)
    else:
        policy=rules(db,args)
        check(policy.enabled and policy.features.push and trusted(cmd.endpoint,provider(cmd.school_id)))
        try:
            key=base64.urlsafe_b64decode(cmd.p256dh+"===")
            auth=base64.urlsafe_b64decode(cmd.auth+"===")
        except ValueError:
            key=auth=b""
        check(len(key)==65 and key[0]==4 and len(auth)==16,"Invalid device keys",422)
        args.update(keys=json.dumps(dict(auth=cmd.auth,p256dh=cmd.p256dh)))
        check(db.scalar(text("""SELECT count(*) FROM study_devices
            WHERE school_id=:sid AND actor=:uid AND endpoint<>:endpoint"""),args)<5,
            "Remove an old device before registering another",409)
        db.execute(text("""INSERT INTO study_devices VALUES(:sid,:uid,:endpoint,CAST(:keys AS jsonb))
            ON CONFLICT(school_id,actor,endpoint) DO UPDATE SET keys=EXCLUDED.keys"""),args)
    db.commit()
    return {"ok":True}


Coord=Annotated[int,Field(ge=0,le=1000)]


class Stroke(BaseModel):
    school_id:UUID
    gid:UUID
    room:UUID
    points:list[tuple[Coord,Coord]]=Field(min_length=2,max_length=250)
    pen:Literal["teal","blue","red","black"]


@router.post("/board")
def draw(cmd:Stroke,db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    args,_,flags=group_access(db,ctx,cmd.school_id,cmd.gid,True)
    check(flags["boards"] and flags["live"])
    args.update(room=cmd.room,key=uuid4(),details=json.dumps(dict(stroke=cmd.points,pen=cmd.pen)))
    check(db.scalar(text("""SELECT 1 FROM study_entries WHERE gid=:gid AND id=:room AND NOT hidden
        AND channel='live' AND expires>clock_timestamp()"""),args),"Room closed")
    check(db.scalar(text("""SELECT count(*) FROM study_entries WHERE parent=:room AND NOT hidden
        AND details ? 'stroke'"""),args)<300,"Board full",409)
    db.execute(text("""INSERT INTO study_entries(gid,id,author,body,parent,details)
        VALUES(:gid,:key,:me,'Whiteboard stroke',:room,CAST(:details AS jsonb))"""),args)
    db.commit()
    return {"ok":True}
