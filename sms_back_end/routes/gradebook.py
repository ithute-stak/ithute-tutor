"""Mark moderation and immutable school grade book versions."""
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text, or_
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import User, Person, StudentEnrollment, Student, Subject
from routes import academic_core as ac
from routes.workspace_access import lock_admins
from utils.school_context import SchoolContext, require_school_roles
from utils.school_policy import rules_for
from utils.registration import selected
from utils.term_indicators import enrich

router = APIRouter(prefix="/academic/gradebook",tags=["Grade book"])
manager = require_school_roles(*ac.ACADEMIC_MANAGERS)
writer = require_school_roles(*ac.ACADEMIC_WRITERS)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    school_id: UUID
    note: str = Field(min_length=1,max_length=500)


class Decision(Command):
    version: UUID | None
    sheet: list[dict]
    student: UUID | None = None
    score: Decimal | None = Field(default=None,ge=0,max_digits=10,decimal_places=2)


def append(db,ctx,room,term,kind,note,data,assessment=None):
    key = uuid4()
    db.execute(text("""INSERT INTO grade_events(school_id,id,actor,classroom,term,assessment,kind,note,data)
        VALUES (:sid,:key,:actor,:room,:term,:assessment,:kind,:note,CAST(:data AS jsonb))"""),
        dict(sid=ctx.school_id,key=key,actor=ctx.user_id,room=room,term=term,assessment=assessment,
             kind=kind,note=note,data=json.dumps(jsonable_encoder(data))))
    return key


def event(db,ctx,a,kind,note,data):
    return append(db,ctx,a.class_id,a.term_id,kind,note,data,a.id)


def history(db,sid,assessment):
    return db.execute(text("""SELECT id,actor,created_at,kind,note,data FROM grade_events
        WHERE school_id=:sid AND assessment=:aid ORDER BY created_at DESC,id DESC"""),
        dict(sid=sid,aid=assessment)).mappings().all()


def sheet_for(db,ctx,a):
    return jsonable_encoder(sorted(ac.mark_sheet(a.id,db,ctx),key=lambda x:str(x["id"])))


def state(events,sheet,mode):
    if not events or events[0].kind=="entered":
        return "draft"
    last = events[0]
    if last.kind in ("submitted","approved","returned"):
        if last.data["sheet"]==sheet and last.data["mode"]==mode:
            return last.kind
    return "changed"


def guard_publication(db,ctx,a,lock):
    mode = rules_for(db,ctx.school_id).gradebook.moderation
    if mode=="off":
        return
    events=history(db,ctx.school_id,a.id)
    if lock is not True or state(events,sheet_for(db,ctx,a),mode)!="approved":
        raise HTTPException(409,"Review the current mark sheet before publishing and locking.")


@router.get("/reviews/{assessment}")
def review(assessment: UUID, db: Session=Depends(get_db), context: SchoolContext=Depends(writer)):
    sid=context.school_id
    a=db.query(ac.Assessment).filter_by(school_id=sid,id=assessment).first()
    if not a:
        raise HTTPException(404,"Assessment not found.")
    sheet=sheet_for(db,context,a)
    book=rules_for(db,sid).gradebook
    events=history(db,sid,a.id)
    actors={u.id:u.username for u in db.query(User).filter(User.id.in_({e.actor for e in events}))} if events else {}
    return dict(sheet=sheet,version=events[0].id if events else None,mode=book.moderation,
                overrides=book.overrides,locked=a.is_locked or a.is_published,
                status=state(events,sheet,book.moderation),history=[
        dict(id=e.id,actor=actors.get(e.actor,str(e.actor)),created=e.created_at,kind=e.kind,note=e.note,
             change=e.data if e.kind in ("override","edit","entered") else None) for e in events])


@router.post("/reviews/{assessment}/{action}")
def decide(assessment: UUID, action: Literal["submit","approve","return","override"], payload: Decision,
           db: Session=Depends(get_db),context: SchoolContext=Depends(writer)):
    sid=context.school_id
    if payload.school_id!=sid:
        raise HTTPException(409,"School changed.")
    if action!="submit":
        manager(context)
    lock_admins(db,sid)
    a=ac.editable_assessment(db,context,assessment)
    if a.is_published or a.is_locked:
        raise HTTPException(409,"This assessment is already published or locked.")
    sheet=sheet_for(db,context,a)
    events=history(db,sid,a.id)
    if (events[0].id if events else None)!=payload.version or sheet!=payload.sheet:
        raise HTTPException(409,"The marks or review changed. Reload before continuing.")
    book=rules_for(db,sid).gradebook
    mode=book.moderation
    status=state(events,sheet,mode)
    data=dict(sheet=sheet,mode=mode)
    if action=="override":
        row=next((r for r in sheet if r["id"]==str(payload.student)),None)
        if (not book.overrides or not row or not row["saved"] or row["source"] or row["linked"]
                or payload.score is None or payload.score>a.max_score):
            raise HTTPException(409,"Choose a saved manual mark and a valid replacement score.")
        result=db.query(ac.AssessmentResult).filter_by(school_id=sid,assessment_id=a.id,student_id=payload.student).one()
        if result.score==payload.score:
            raise HTTPException(422,"Choose a different score.")
        data=dict(student=row["name"],number=row["number"],before=row["score"] or row["state"],after=str(payload.score))
        result.score=payload.score
        result.is_absent=result.is_excused=False
        kind="override"
    elif mode=="off":
        raise HTTPException(409,"Moderation is disabled.")
    elif action=="submit":
        if status in ("submitted","approved") or not sheet or any(not r["saved"] or
                (r["state"]=="score" and not r["score"]) for r in sheet):
            raise HTTPException(409,"Complete the mark sheet and submit only once.")
        kind="submitted"
    else:
        if status!="submitted":
            raise HTTPException(409,"Submit the current marks before review.")
        if action=="approve" and mode=="independent" and (events[0].actor==context.user_id or
                any(e.actor==context.user_id and e.kind in ("override","edit","entered") for e in events)):
            raise HTTPException(403,"Another academic manager must approve this submission.")
        kind="approved" if action=="approve" else "returned"
    key=event(db,context,a,kind,payload.note,data)
    db.commit()
    return dict(id=key)


def analysis(db,ctx,room,term):
    sid=ctx.school_id
    classroom=ac._school_class(db,sid,room)
    period=ac._term(db,sid,term)
    policy=rules_for(db,sid).for_grade(classroom.grade_id)
    book=policy.gradebook
    tests=db.query(ac.Assessment,Subject).join(Subject,Subject.id==ac.Assessment.subject_id).filter(
        ac.Assessment.school_id==sid,ac.Assessment.class_id==room,ac.Assessment.term_id==term,
        ac.Assessment.is_published.is_(True)).order_by(ac.Assessment.assessment_date,ac.Assessment.id).all()
    people=db.query(StudentEnrollment,Student,Person).join(Student,Student.id==StudentEnrollment.student_id).join(
        Person,Person.id==Student.id).filter(StudentEnrollment.school_id==sid,StudentEnrollment.class_id==room,
        StudentEnrollment.academic_year_id==period.academic_year_id,StudentEnrollment.start_date<=period.end_date,
        or_(StudentEnrollment.end_date.is_(None),StudentEnrollment.end_date>=period.start_date)
    ).order_by(Person.last_name,Person.first_name,StudentEnrollment.start_date.desc()).all()
    results={(r.assessment_id,r.student_id):r for r in db.query(ac.AssessmentResult).filter(
        ac.AssessmentResult.school_id==sid,ac.AssessmentResult.assessment_id.in_([a.id for a,_ in tests]))}
    register,exceptions,ranked=[],[],[]
    scores=defaultdict(list)
    distribution=Counter()
    seen=set()
    for placement,student,person in people:
        if student.id in seen:
            continue
        seen.add(student.id)
        choices=selected(db,placement)
        name=f"{person.first_name} {person.last_name} · {student.admission_number}"
        rows=[]
        incomplete=False
        expected={}
        for a,subject in tests:
            if choices is not None and subject.id not in choices:
                continue
            result=results.get((a.id,student.id))
            reason=None
            if result is None:
                reason="Missing"
            elif result.is_excused:
                reason="Excused"
            elif result.is_absent:
                reason="Absent"
            elif result.score is None:
                reason="Missing"
            if reason:
                exceptions.append(dict(learner=name,subject=subject.name,assessment=a.title,status=reason))
                incomplete |= reason!="Excused"
                if reason=="Excused":
                    continue
            expected[subject.id]=subject
            if result:
                rows.append((result,a,subject))
        subjects,mean=ac.summarize_results(rows,expected.values(),policy)
        if len(subjects)!=len(expected) or any(x["percentage"] is None for x in subjects):
            incomplete=True
        mean,indicators=enrich(db,sid,placement,period.id,policy,subjects,mean)
        for line in subjects:
            score=line["percentage"]
            if score is not None:
                scores[line["subject"]].append(score)
        entry=dict(learner=name,average=mean,grade=policy.grade(mean),status="Incomplete" if incomplete or mean is None else "Complete")
        if book.gpa:
            entry["GPA"]=None if incomplete else indicators["gpa"]
        if book.credits:
            entry.update(indicators["credits"])
        if book.attendance:
            entry["attendance"]=indicators["attendance_contribution"]["rate"]
        register.append(entry)
        if entry["status"]=="Complete":
            ranked.append(dict(learner=name,average=mean))
            distribution[entry["grade"] or "Ungraded"]+=1
        else:
            distribution["Incomplete"]+=1
    ranked.sort(key=lambda x:-x["average"])
    for i,row in enumerate(ranked):
        row["position"]=ranked[i-1]["position"] if i and row["average"]==ranked[i-1]["average"] else i+1
    summaries=[]
    for name,marks in sorted(scores.items()):
        line=dict(subject=name,scored=len(marks),average=round(sum(marks)/len(marks),2),lowest=min(marks),highest=max(marks))
        if book.pass_mark is not None:
            line["pass rate (%)"]=round(100*sum(m>=book.pass_mark for m in marks)/len(marks),2)
        summaries.append(line)
    return {"Term register":register,"Subject performance":summaries,
            "Grade distribution":[dict(grade=k,learners=v) for k,v in distribution.items()],
            "Missing and exempt marks":exceptions,"Class positions":ranked}


@router.get("/reports")
def reports(room: UUID, term: UUID, version: UUID | None=None, db: Session=Depends(get_db),
            context: SchoolContext=Depends(manager)):
    params=dict(sid=context.school_id,room=room,term=term)
    versions=db.execute(text("""SELECT id,note,created_at FROM grade_events
        WHERE school_id=:sid AND classroom=:room AND term=:term AND kind='snapshot'
        ORDER BY created_at DESC"""),params).mappings().all()
    if version:
        saved=db.scalar(text("""SELECT data FROM grade_events WHERE school_id=:sid AND classroom=:room
            AND term=:term AND kind='snapshot' AND id=:id"""),dict(**params,id=version))
        if not saved:
            raise HTTPException(404,"Snapshot unavailable.")
        tables=saved["reports"]
    else:
        tables=analysis(db,context,room,term)
    return dict(versions=versions,reports=tables)


@router.post("/snapshot")
def capture(room: UUID, term: UUID, payload: Command, db: Session=Depends(get_db),
            context: SchoolContext=Depends(manager)):
    if payload.school_id!=context.school_id:
        raise HTTPException(409,"School changed.")
    sid=context.school_id
    lock_admins(db,sid)
    assessments=db.query(ac.Assessment).filter_by(school_id=sid,class_id=room,term_id=term,
        is_published=True).order_by(ac.Assessment.id).with_for_update().all()
    if not assessments:
        raise HTTPException(409,"Publish marks first.")
    pack=analysis(db,context,room,term)
    if not pack["Term register"]:
        raise HTTPException(409,"No learners for this selection.")
    data=dict(reports=pack,rules=rules_for(db,sid).model_dump(mode="json"),
              assessments=[dict(id=a.id,title=a.title,subject=a.subject_id,category=a.assessment_type,
                                weight=str(a.weight),maximum=str(a.max_score)) for a in assessments],
              marks=[dict(assessment=r.assessment_id,student=r.student_id,score=str(r.score) if r.score is not None else None,
                          absent=r.is_absent,excused=r.is_excused) for r in db.query(ac.AssessmentResult).filter(
                     ac.AssessmentResult.school_id==sid,ac.AssessmentResult.assessment_id.in_([a.id for a in assessments]))])
    key=append(db,context,room,term,"snapshot",payload.note,data)
    db.commit()
    return dict(id=key)
