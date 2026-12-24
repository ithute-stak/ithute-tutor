"""Opt-in, fill-only CSV imports with a fresh preview and guarded reversal."""
import csv
import hashlib
import json
from io import StringIO
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes import records
from routes.finance_management.planning import Fields
from routes.rollout import admin, current
from routes.workspace_access import record
from utils.school_context import SchoolContext


router = APIRouter(prefix="/workspace/rollout", tags=["School rollout"])


class Request(Fields):
    school_id: UUID
    revision: int


class Batch(Request):
    field: UUID
    csv_text: str = Field(min_length=1, max_length=500000)
    preview: UUID | None = None


def parse(data, limit, definition):
    rows = {}
    reader = csv.reader(StringIO(data.lstrip("\ufeff")), strict=True)
    try:
        if next(reader,None)!=["admission_number","value"]:
            raise HTTPException(422,"Use the header admission_number,value")
        for line in reader:
            if len(line)!=2 or not all(x.strip() for x in line) or any("\0" in x for x in line):
                raise HTTPException(422,f"Check both columns on line {reader.line_num}.")
            number,value = (x.strip() for x in line)
            if number in rows:
                raise HTTPException(422,f"Duplicate admission number on line {reader.line_num}.")
            if len(rows)>=limit:
                raise HTTPException(422,"Split this file to fit the school's batch limit.")
            records.validate_value(definition,value)
            rows[number] = value
    except csv.Error:
        raise HTTPException(422,"Invalid CSV formatting.") from None
    if not rows:
        raise HTTPException(422,"Add at least one learner.")
    return rows


def event(db,sid,key,action):
    row = db.execute(text("""SELECT actor_id,details FROM tutor_access_log
        WHERE school_id=:sid AND id=:key AND action=:action"""),
        dict(sid=sid,key=key,action=action)).first()
    if not row:
        raise HTTPException(404,"Batch unavailable.")
    return row


@router.post("/import")
def migrate(cmd: Batch, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    sid = ctx.school_id
    state = current(cmd,db,ctx)
    controls = state["controls"]
    field = str(cmd.field)
    if field not in controls["import_fields"] or "records" not in state["modules"]:
        raise HTTPException(403,"This field is not enabled for migration.")
    settings = records.settings(db,sid)
    definition = next((f for f in settings.fields if f.id==cmd.field and f.kind=="student" and
                       not f.archived and f.format!="multiple"),None)
    if not definition:
        raise HTTPException(409,"Update the plan to use an active field.")
    rows = parse(cmd.csv_text,controls["batch_limit"],definition)
    matches = db.execute(text("""SELECT s.admission_number,s.id,r.revision,r.data
        FROM students s LEFT JOIN school_records r ON r.school_id=:sid AND r.kind='student' AND r.target=s.id
        WHERE s.admission_number=ANY(:numbers) AND EXISTS (SELECT 1 FROM student_enrollments e
        WHERE e.student_id=s.id AND e.school_id=:sid AND e.is_current AND e.status='active')
        ORDER BY s.id FOR UPDATE OF s"""),dict(sid=sid,numbers=list(rows))).all()
    if len(matches)!=len(rows):
        raise HTTPException(422,"Every admission number must match an active learner at this school.")
    changes = []
    for item in matches:
        data = item.data or dict(values={},subjects=[],departments=[])
        if field in data["values"]:
            raise HTTPException(409,"At least one field already has a value. No rows changed.")
        data["values"][field] = rows[item.admission_number]
        for f in settings.fields:
            if f.kind=="student" and f.required and not f.archived:
                records.validate_value(f,data["values"].get(str(f.id)))
        changes.append(dict(sid=sid,key=item.id,data=json.dumps(data),revision=(item.revision or 0)+1))
    targets = {str(x["key"]):x["revision"] for x in changes}
    proof = dict(revision=cmd.revision,settings=settings.revision,field=field,targets=targets,
                 digest=hashlib.sha256(cmd.csv_text.encode()).hexdigest())
    if not cmd.preview:
        preview = record(db,sid,ctx.user_id,"rollout.preview",proof)
        db.commit()
        return dict(preview=preview, count=len(changes), label=definition.label, visible=definition.visible)
    previous = event(db,sid,cmd.preview,"rollout.preview")
    if previous.actor_id!=ctx.user_id or previous.details!=proof:
        raise HTTPException(409,"File or records changed. Preview again.")
    for change in changes:
        result = db.execute(text("""INSERT INTO school_records(school_id,kind,target,revision,data)
            VALUES(:sid,'student',:key,:revision,CAST(:data AS jsonb))
            ON CONFLICT(school_id,kind,target) DO UPDATE SET data=excluded.data,revision=excluded.revision
            WHERE school_records.revision=excluded.revision-1"""),change)
        if result.rowcount!=1:
            raise HTTPException(409,"Profile changed. Preview again.")
    batch = record(db,sid,ctx.user_id,"rollout.import",dict(targets=targets,field=field,
        label=definition.label,settings=settings.revision,preview=str(cmd.preview),count=len(changes)))
    db.commit()
    return dict(batch=batch,count=len(changes))


@router.post("/undo/{key}")
def undo(key: UUID, cmd: Request, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    sid = ctx.school_id
    current(cmd,db,ctx)
    details = event(db,sid,key,"rollout.import").details
    if records.settings(db,sid).revision!=details["settings"]:
        raise HTTPException(409,"Record settings changed. Review this batch manually.")
    updates = []
    for target,version in details["targets"].items():
        row = db.execute(text("""SELECT revision,data FROM school_records
            WHERE school_id=:sid AND target=:key AND kind='student' FOR UPDATE"""),
            dict(sid=sid,key=UUID(target))).first()
        if not row or row.revision!=version or details["field"] not in row.data["values"]:
            raise HTTPException(409,"A profile changed or this batch was reversed. No rows changed.")
        del row.data["values"][details["field"]]
        updates.append(dict(sid=sid,key=UUID(target),data=json.dumps(row.data)))
    db.execute(text("""UPDATE school_records SET revision=revision+1,data=CAST(:data AS jsonb)
        WHERE school_id=:sid AND target=:key AND kind='student'"""),updates)
    record(db,sid,ctx.user_id,"rollout.undo",dict(batch=str(key),count=len(updates)))
    db.commit()
    return dict(count=len(updates))
