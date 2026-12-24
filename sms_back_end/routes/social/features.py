"""Effective group policy, structured posts and activity summaries."""
import base64
from io import BytesIO
import json
from typing import Annotated, Literal

from fastapi import HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

Channel = Literal["post", "profile", "rich", "story", "chat", "live"]
Reaction = Annotated[str, Field(min_length=1, max_length=22, pattern=r"^[\w -]+$")]
switches = ("profile", "rich", "story", "reactions", "chat", "live", "notifications", "discovery",
            "photos", "following", "videos", "pdf", "private", "voice", "video_calls",
            "boards", "push", "recommendations")


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    photos: bool = False
    following: bool = False
    videos: bool = False
    pdf: bool = False
    private: bool = False
    voice: bool = False
    video_calls: bool = False
    boards: bool = False
    push: bool = False
    recommendations: bool = False
    file_mb: int = Field(5, ge=1, le=20)
    call_minutes: int = Field(15, ge=1, le=60)
    profile: bool = False
    rich: bool = False
    story: bool = False
    reactions: bool = False
    chat: bool = False
    live: bool = False
    notifications: bool = False
    discovery: bool = False
    story_hours: int = Field(24, ge=1, le=168)
    live_minutes: int = Field(45, ge=5, le=240)
    labels: list[Reaction] = Field(default=["Helpful", "Brilliant", "Curious", "Love"], min_length=1, max_length=8)


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    heading: str = Field("", max_length=90)
    code: str = Field("", max_length=1800)
    options: list[Annotated[str, Field(min_length=1,max_length=65)]] = Field(default=[], max_length=6)
    image: str = Field("", max_length=650000)
    accent: Literal["mint", "indigo", "amber", "rose"] = "mint"


def effective(local, host):
    remote = Features(**host)
    combined = {k: getattr(local,k) and getattr(remote,k) for k in switches}
    combined["labels"] = list(dict.fromkeys(label for label in remote.labels if label in local.labels))
    combined["reactions"] &= bool(combined["labels"])
    for key in ("file_mb","call_minutes"):
        combined[key] = min(getattr(local,key),getattr(remote,key))
    combined["story_hours"] = min(local.story_hours, remote.story_hours)
    combined["live_minutes"] = min(local.live_minutes, remote.live_minutes)
    return combined


def require(ok, reason="Feature unavailable", status=403):
    if not ok:
        raise HTTPException(status, reason)


def clean_image(encoded):
    # Re-encode still images, stripping metadata and rejecting active formats.
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 4000000 or getattr(image, "is_animated", False):
                raise ValueError
            image.thumbnail((900, 900))
            clean = ImageOps.exif_transpose(image).convert("RGB")
            out = BytesIO()
            clean.save(out, "JPEG", quality=78)
            if out.tell() > 240000:
                raise ValueError
            return base64.b64encode(out.getvalue()).decode()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(422, "Choose a smaller static JPEG, PNG or WebP image.")


def publish(db, args, cmd, features, owner):
    channel = cmd.channel
    require(features.get(channel))
    require(cmd.body, "Add a description", 422)
    details = cmd.details
    data = dict(accent=details.accent)
    minutes = None
    if channel == "profile":
        require(len(cmd.body) <= 300, "Keep your introduction under 300 characters.", 422)
        data.update(heading=details.heading)
        if details.image:
            require(features["photos"])
            data["image"] = clean_image(details.image)
        db.execute(text("""UPDATE study_entries SET hidden=true WHERE author=:me
            AND gid=:gid AND channel='profile' AND NOT hidden"""), args)
    elif channel == "rich":
        options = details.options
        require(len(options) != 1 and len({v.casefold() for v in options}) == len(options),
                "Enter at least two different poll options or leave the poll blank.", 422)
        data.update(heading=details.heading, code=details.code, options=options)
        if details.image:
            data["image"] = clean_image(details.image)
    elif channel == "story":
        minutes = features["story_hours"] * 60
    elif channel == "live":
        require(owner, "Only the group owner can start a study room")
        require(not db.scalar(text("""SELECT 1 FROM study_entries WHERE gid=:gid AND channel='live'
            AND NOT hidden AND expires>clock_timestamp()"""),args), "A study room is already open", 409)
        minutes = features["live_minutes"]
    db.execute(text("""INSERT INTO study_entries(gid,id,author,body,channel,details,expires)
        VALUES (:gid,:key,:me,:body,:channel,CAST(:data AS jsonb),
        clock_timestamp()+CAST(:minutes AS integer)*interval '1 minute')"""),
        dict(args, channel=channel, data=json.dumps(data), minutes=minutes))


def choose(db, args, cmd, target, features):
    if cmd.action == "react":
        require(features["reactions"] and cmd.choice in features["labels"])
        kind = "reaction"
    else:
        require(target.channel == "rich" and cmd.choice in target.details.get("options", []))
        kind = "vote"
    params = dict(args, choice=cmd.choice, kind=kind)
    previous = db.scalar(text("""DELETE FROM study_marks WHERE entry=:target AND member=:me
        AND kind=:kind RETURNING choice"""), params)
    if previous != cmd.choice:
        db.execute(text("""INSERT INTO study_marks(gid,entry,member,kind,choice)
            VALUES (:gid,:target,:me,:kind,:choice)"""), params)


def annotate(db, args, posts, permissions):
    for p in posts.values():
        p.update(reactions={}, votes={}, reaction=None, vote=None)
    for row in db.execute(text("""SELECT r.entry,r.kind,r.choice,count(*) AS total,
        bool_or(m.actor=:uid AND m.school_id=:sid) AS mine
        FROM study_marks r JOIN study_members m ON m.id=r.member
        WHERE r.entry=ANY(:posts) AND r.kind IN ('reaction','vote')
        GROUP BY r.entry,r.kind,r.choice"""), args):
        p = posts[row.entry]
        flags = permissions[p["gid"]]
        if row.kind == "reaction" and (not flags["reactions"] or row.choice not in flags["labels"]):
            continue
        p[row.kind+"s"][row.choice] = row.total
        if row.mine:
            p[row.kind] = row.choice


def channels(db, args, groups, eligible, view, search):
    permissions = {g["id"]: g["features"] for g in groups}
    for name in switches:
        args[name+"_ids"] = [gid for gid in eligible if permissions[gid][name]]
    args.update(view=view, search=search.strip().lower())
    # Only count events the viewer can still open. No school-wide broadcast.
    if args["notifications_ids"] and not args["manage"]:
        counts = db.execute(text("""SELECT e.gid,count(*) AS total FROM study_entries e
            JOIN study_members m ON m.gid=e.gid AND m.actor=:uid AND m.school_id=:sid
            LEFT JOIN study_entries p ON p.id=e.parent LEFT JOIN study_entries s ON s.id=e.source
            WHERE e.gid=ANY(:notifications_ids) AND e.created>m.seen AND e.author!=m.id
            AND NOT e.hidden AND NOT coalesce(p.hidden,false) AND NOT coalesce(s.hidden,false)
            AND (coalesce(p.expires,e.expires) IS NULL OR coalesce(p.expires,e.expires)>clock_timestamp())
            AND (coalesce(p.channel,e.channel)='post' OR
                (coalesce(p.channel,e.channel)='rich' AND e.gid=ANY(:rich_ids)) OR
                (coalesce(p.channel,e.channel)='chat' AND e.gid=ANY(:chat_ids)) OR
                (coalesce(p.channel,e.channel)='live' AND e.gid=ANY(:live_ids)) OR
                (coalesce(p.channel,e.channel)='story' AND e.gid=ANY(:story_ids)))
            GROUP BY e.gid"""),args)
        totals = {r.gid:r.total for r in counts}
        for group in groups:
            group["unread"] = totals.get(group["id"],0)
    return permissions


visibility = """
    AND (:manage OR e.expires IS NULL OR e.expires>clock_timestamp())
    AND (:manage OR e.channel='post' OR
        (e.channel='rich' AND e.gid=ANY(:rich_ids)) OR
        (e.channel='chat' AND e.gid=ANY(:chat_ids)) OR
        (e.channel='live' AND e.gid=ANY(:live_ids)) OR
        (e.channel='story' AND e.gid=ANY(:story_ids)) OR
        (e.channel='profile' AND e.gid=ANY(:profile_ids)))
    AND (:manage OR NOT (e.details ? 'attachment') OR
        (e.details->>'attachment'='video' AND e.gid=ANY(:videos_ids)) OR
        (e.details->>'attachment'='pdf' AND e.gid=ANY(:pdf_ids)))
    AND (:reports OR (:view='recommended' AND e.gid=ANY(:recommendations_ids)
        AND e.channel IN ('post','rich') AND e.author<>m.id) OR (:view='feed' AND e.channel IN ('post','rich')) OR e.channel=:view
        OR (:view='discover' AND e.gid=ANY(:discovery_ids) AND e.channel IN ('post','rich')
            AND strpos(lower(concat_ws(' ',e.body,e.details->>'heading',e.details->>'code')),:search)>0))
"""
