"""School-owned fields. No writes to shared users, contact identities or enrolments."""
import csv
from datetime import date
from io import StringIO
import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, TypeAdapter, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session, aliased

from database.session import get_db
from database.multi_tenant_school_management.models import (
    ParentStudent, SchoolGradeSubject, Student, StudentEnrollment, Subject, Teacher, User,
)
from routes.workspace_access import admins, lock_admins, record
from utils.school_context import SchoolContext, get_school_context

router = APIRouter(prefix="/school-records", tags=["School records"])
Kind = Literal["student", "guardian", "teacher"]


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Definition(Fields):
    id: UUID
    kind: Kind
    label: str = Field(min_length=1, max_length=80)
    format: Literal["text", "email", "phone", "date", "choice", "multiple", "authorization"]
    choices: list[str] = Field(default_factory=list, max_length=150)
    required: bool = False
    visible: bool = False
    export: bool = False
    archived: bool = False

    @model_validator(mode="after")
    def valid_options(self):
        if (self.format in ("choice", "multiple")) != bool(self.choices):
            raise ValueError("Only choice fields need options.")
        if any(not x or len(x)>100 for x in self.choices) or len({x.casefold() for x in self.choices})!=len(self.choices):
            raise ValueError("Give each option a unique name.")
        if self.format=="authorization" and self.kind!="guardian":
            raise ValueError("Pickup authorisation belongs to a specific guardian link.")
        if self.visible and self.kind=="teacher":
            raise ValueError("Faculty records are private to school administrators.")
        return self


class Version(Fields):
    school_id: UUID
    revision: int = Field(ge=0)


class Settings(Version):
    fields: list[Definition] = Field(default_factory=list, max_length=150)
    siblings: bool = False
    journal: bool = False
    restrict_teaching: bool = False
    departments: dict[str, list[UUID]] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def unique(self):
        if len({f.id for f in self.fields})!=len(self.fields) or len({
                (f.kind,f.label.casefold()) for f in self.fields})!=len(self.fields):
            raise ValueError("Field names must be unique within each record type.")
        if any(not name or len(name)>80 for name in self.departments) or len({
                name.casefold() for name in self.departments})!=len(self.departments):
            raise ValueError("Use distinct department names.")
        if self.restrict_teaching and not any(self.departments.values()):
            raise ValueError("Assign subjects to departments before enabling restrictions.")
        return self


class Profile(Version):
    settings_revision: int
    values: dict[UUID,str|list[str]]
    departments: list[str] = Field(default_factory=list, max_length=100)
    subjects: list[UUID] = Field(default_factory=list, max_length=500)


def settings(db,sid):
    row=db.execute(text("SELECT revision,settings FROM record_settings WHERE school_id=:s"),dict(s=sid)).first()
    return Settings(school_id=sid,revision=row.revision if row else 0,**(row.settings if row else {}))


def subjects(db,sid):
    return dict(db.query(Subject.id,Subject.name).join(SchoolGradeSubject,
        SchoolGradeSubject.subject_id==Subject.id).filter(SchoolGradeSubject.school_id==sid).distinct().all())


def roster(db,sid,kind):
    if kind=="student":
        return db.query(Student.id,User.username,Student.admission_number).join(
            User,User.id==Student.id).join(StudentEnrollment,StudentEnrollment.student_id==Student.id).filter(
                StudentEnrollment.school_id==sid).distinct()
    if kind=="teacher":
        return db.query(Teacher.id,User.username,Teacher.user_id).join(
            User,User.id==Teacher.user_id).filter(Teacher.school_id==sid)
    learner=aliased(User)
    return db.query(ParentStudent.id,User.username,learner.username).join(
        User,User.id==ParentStudent.parent_id).join(learner,learner.id==ParentStudent.student_id).filter(
            ParentStudent.school_id==sid)


def target(db,sid,kind,key):
    model={"student":Student,"guardian":ParentStudent,"teacher":Teacher}[kind]
    if not roster(db,sid,kind).filter(model.id==key).first():
        raise HTTPException(404,"Record unavailable in this school.")


def load(db,sid,kind,key):
    row=db.execute(text("""SELECT revision,data FROM school_records
        WHERE school_id=:s AND kind=:k AND target=:id"""),dict(s=sid,k=kind,id=key)).first()
    return dict(revision=row.revision,**row.data) if row else dict(revision=0,values={},subjects=[],departments=[])


def check_school(db,ctx,payload):
    if payload.school_id!=ctx.school_id:
        raise HTTPException(409,"School changed. Reload records.")
    lock_admins(db,ctx.school_id)
    return settings(db,ctx.school_id)


@router.get("")
def directory(response:Response,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    response.headers["Cache-Control"]="private, no-store"
    sid=context.school_id
    lists={kind:[dict(id=k,name=name,detail=info if kind!="teacher" else "")
                 for k,name,info in roster(db,sid,kind).order_by(User.username)]
           for kind in ("student","guardian","teacher")}
    return dict(settings=settings(db,sid),subjects=subjects(db,sid),people=lists)


@router.put("/settings")
def configure(payload:Settings,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    current=check_school(db,context,payload)
    sid=context.school_id
    if current.revision!=payload.revision:
        raise HTTPException(409,"Reload the latest record settings.")
    new={f.id:f for f in payload.fields}
    for old in current.fields:
        replacement=new.get(old.id)
        if not replacement or (old.kind,old.format)!=(replacement.kind,replacement.format):
            raise HTTPException(422,"Archive existing fields instead of changing their type.")
    offered=set(subjects(db,sid))
    if any(not set(ids)<=offered for ids in payload.departments.values()):
        raise HTTPException(422,"Use subjects offered by this school.")
    data=payload.model_dump_json(exclude={"school_id","revision"})
    db.execute(text("""INSERT INTO record_settings VALUES(:s,1,CAST(:data AS jsonb))
        ON CONFLICT(school_id) DO UPDATE SET revision=record_settings.revision+1,settings=excluded.settings"""),
        dict(s=sid,data=data))
    record(db,sid,context.user_id,"records.settings",dict(revision=current.revision+1))
    result=settings(db,sid)
    db.commit()
    return result


def validate_value(f,v):
    if v is None or v=="" or v==[]:
        if f.required:
            raise HTTPException(422,"Complete "+f.label)
        return
    if f.format=="multiple":
        valid=isinstance(v,list) and len(v)==len(set(v)) and set(v)<=set(f.choices)
    else:
        valid=isinstance(v,str) and len(v)<=500
        if valid:
            try:
                if f.format=="date":
                    valid=date.fromisoformat(v).isoformat()==v
                if f.format=="email":
                    TypeAdapter(EmailStr).validate_python(v)
                if f.format=="phone":
                    valid=any(c.isdigit() for c in v) and all(c in "+()- .0123456789" for c in v)
                if f.format=="choice":
                    valid=v in f.choices
                if f.format=="authorization":
                    valid=v in ("approved","denied")
            except ValueError:
                valid=False
    if not valid:
        raise HTTPException(422,"Check "+f.label)


@router.get("/profile/{kind}/{key}")
def profile(kind:Kind,key:UUID,response:Response,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    response.headers["Cache-Control"]="private, no-store"
    sid=context.school_id
    target(db,sid,kind,key)
    data=load(db,sid,kind,key)
    config=settings(db,sid)
    allowed={str(f.id) for f in config.fields if f.kind==kind and not f.archived}
    data["values"]={k:v for k,v in data["values"].items() if k in allowed}
    return dict(**data,school_id=sid,settings_revision=config.revision)


@router.put("/profile/{kind}/{key}")
def save(kind:Kind,key:UUID,payload:Profile,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    config=check_school(db,context,payload)
    sid=context.school_id
    target(db,sid,kind,key)
    previous=load(db,sid,kind,key)
    if config.revision!=payload.settings_revision or previous["revision"]!=payload.revision:
        raise HTTPException(409,"The record or its fields changed. Reload before saving.")
    active={f.id:f for f in config.fields if f.kind==kind and not f.archived}
    if not set(payload.values)<=set(active):
        raise HTTPException(422,"Unknown profile field.")
    values=previous["values"].copy()
    for k,f in active.items():
        value=payload.values.get(k)
        validate_value(f,value)
        if value:
            values[str(k)]=value
        else:
            values.pop(str(k),None)
    if payload.subjects or payload.departments:
        if (kind!="teacher" or not set(payload.departments)<=set(config.departments)
                or not set(payload.subjects)<=set(subjects(db,sid))):
            raise HTTPException(422,"Choose this school's departments and subjects.")
    data=dict(values=values,departments=payload.departments,subjects=list(map(str,payload.subjects)))
    db.execute(text("""INSERT INTO school_records VALUES(:s,:k,:id,1,CAST(:data AS jsonb))
        ON CONFLICT(school_id,kind,target) DO UPDATE SET data=excluded.data, revision=school_records.revision+1"""),
        dict(s=sid,k=kind,id=key,data=json.dumps(data)))
    record(db,sid,context.user_id,"records.update",dict(kind=kind,target=str(key),revision=payload.revision+1,
           changed=[str(k) for k in active if previous["values"].get(str(k))!=values.get(str(k))]))
    db.commit()
    return {"revision":payload.revision+1}


def check_assignment(db,sid,teacher,subject):
    lock_admins(db,sid)
    config=settings(db,sid)
    if config.restrict_teaching:
        data=load(db,sid,"teacher",teacher)
        if str(subject) not in data["subjects"] or not any(
                subject in config.departments.get(d,[]) for d in data["departments"]):
            raise HTTPException(409,"Approve the teacher for this subject and its department in School records.")


@router.get("/family/{student}")
def family(student:UUID,response:Response,db:Session=Depends(get_db),context:SchoolContext=Depends(get_school_context)):
    response.headers["Cache-Control"]="private, no-store"
    sid=context.school_id
    links={"student":student}
    if context.role in ("guardian","parent"):
        link=db.query(ParentStudent).filter_by(school_id=sid,parent_id=context.user_id,student_id=student).first()
        if not link:
            raise HTTPException(403,"No linked learner.")
        links["guardian"]=link.id
    elif context.role not in ("student","prefect") or student!=context.user_id:
        raise HTTPException(403,"No linked learner.")
    if not db.query(StudentEnrollment).filter_by(school_id=sid,student_id=student,is_current=True,status="active").first():
        raise HTTPException(403,"No current enrolment.")
    data={k:load(db,sid,k,v)["values"] for k,v in links.items()}
    return [dict(kind=f.kind,label=f.label,value=data[f.kind][str(f.id)])
            for f in settings(db,sid).fields if not f.archived and f.visible and f.kind in data
            and str(f.id) in data[f.kind]]


@router.get("/export/{kind}")
def export(kind:Kind,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    sid=context.school_id
    columns=[f for f in settings(db,sid).fields if f.kind==kind and not f.archived and f.export]
    if not columns:
        raise HTTPException(409,"Select export fields first.")
    values={key:data["values"] for key,data in db.execute(text(
        "SELECT target,data FROM school_records WHERE school_id=:s AND kind=:k"),dict(s=sid,k=kind))}
    def cell(value):
        value=" / ".join(value) if isinstance(value,list) else str(value or "")
        return "'"+value if value.lstrip().startswith(("=","+","-","@")) else value
    output=StringIO()
    writer=csv.writer(output)
    writer.writerow(["Name",{"student":"Admission number","guardian":"Learner","teacher":"Record ID"}[kind],
                     *[cell(f.label) for f in columns]])
    for key,name,detail in roster(db,sid,kind).order_by(User.username):
        writer.writerow([cell(name),cell(key if kind=="teacher" else detail),
                         *[cell(values.get(key,{}).get(str(f.id))) for f in columns]])
    record(db,sid,context.user_id,"records.export",dict(kind=kind,fields=[str(f.id) for f in columns]))
    db.commit()
    return Response("\ufeff"+output.getvalue(),media_type="text/csv",
                    headers={"Cache-Control":"private, no-store",
                             "Content-Disposition":f'attachment; filename="{kind}-contacts.csv"'})


class Sibling(Fields):
    school_id: UUID
    sibling: UUID
    confirmed: bool


class Note(Fields):
    school_id: UUID
    day: date
    entry: str = Field(min_length=1,max_length=1500)


@router.get("/learner/{key}")
def history(key:UUID,response:Response,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    response.headers["Cache-Control"]="private, no-store"
    sid=context.school_id
    target(db,sid,"student",key)
    config=settings(db,sid)
    siblings=db.scalars(text("""SELECT CASE WHEN first_id=:id THEN second_id ELSE first_id END
        FROM learner_siblings WHERE school_id=:s AND :id IN (first_id,second_id)"""),
        dict(s=sid,id=key)).all() if config.siblings else []
    notes=db.execute(text("""SELECT id,day,entry,actor FROM learner_journal WHERE school_id=:s
        AND learner=:id ORDER BY day DESC,created_at DESC"""),dict(s=sid,id=key)).mappings().all() if config.journal else []
    return dict(siblings=siblings,notes=notes)


@router.put("/learner/{key}/sibling")
def sibling(key:UUID,payload:Sibling,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    sid=context.school_id
    if sid!=payload.school_id or key==payload.sibling:
        raise HTTPException(422,"Choose another learner at this school.")
    lock_admins(db,sid)
    if not settings(db,sid).siblings:
        raise HTTPException(409,"Enable sibling links first.")
    for student in [key,payload.sibling]:
        target(db,sid,"student",student)
    first,second=sorted([key,payload.sibling])
    statement=("INSERT INTO learner_siblings VALUES(:s,:a,:b) ON CONFLICT DO NOTHING" if payload.confirmed
               else "DELETE FROM learner_siblings WHERE school_id=:s AND first_id=:a AND second_id=:b")
    db.execute(text(statement),dict(s=sid,a=first,b=second))
    record(db,sid,context.user_id,"records.sibling",dict(learner=str(key),sibling=str(payload.sibling),linked=payload.confirmed))
    db.commit()
    return {"confirmed":payload.confirmed}


@router.post("/learner/{key}/journal")
def journal(key:UUID,payload:Note,db:Session=Depends(get_db),context:SchoolContext=Depends(admins)):
    sid=context.school_id
    if sid!=payload.school_id:
        raise HTTPException(409,"School changed.")
    lock_admins(db,sid)
    if not settings(db,sid).journal:
        raise HTTPException(409,"Enable the private journal first.")
    target(db,sid,"student",key)
    note=uuid4()
    db.execute(text("""INSERT INTO learner_journal(school_id,learner,id,actor,day,entry)
        VALUES(:s,:k,:id,:actor,:day,:entry)"""),
        dict(s=sid,k=key,id=note,actor=context.user_id,day=payload.day,entry=payload.entry))
    record(db,sid,context.user_id,"records.journal",dict(learner=str(key),id=str(note)))
    db.commit()
    return {"id":note}
