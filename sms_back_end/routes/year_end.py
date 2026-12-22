"""School-wide, previewed and atomic academic year transitions."""
from collections import Counter, defaultdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    Class, Grade, Person, School, SchoolClass, SchoolMembership, Student, StudentEnrollment, Subject,
)
from database.multi_tenant_school_management.models.academic_core import (
    AcademicTerm, AcademicYear, Assessment, AssessmentResult,
)
from database.multi_tenant_school_management.models.student_transfer import StudentTransfer
from routes.academic_core import ACADEMIC_MANAGERS, summarize_results
from routes.workspace_access import record
from utils.school_context import SchoolContext, require_school_roles
from utils.school_date import school_today
from utils.school_policy import configuration

router = APIRouter(prefix="/academic/year-end", tags=["Academic year-end"])
managers = require_school_roles(*ACADEMIC_MANAGERS)


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Choice(Fields):
    enrollment: UUID
    action: Literal["promote", "repeat", "graduate"]
    destination: UUID | None = None


class Plan(Fields):
    school_id: UUID
    source: UUID
    target: UUID
    decisions: list[Choice]
    reason: str = Field(default="", max_length=500)


class Confirm(Fields):
    school_id: UUID
    preview: UUID
    confirm: Literal[True]


def _scores(db, sid, term, policy):
    expected, results = defaultdict(list), defaultdict(list)
    for room, subject in db.query(Assessment.class_id, Subject).join(
        Subject, Subject.id == Assessment.subject_id
    ).filter(Assessment.school_id == sid, Assessment.term_id == term.id, Assessment.is_published.is_(True)):
        expected[room].append(subject)
    for row in db.query(AssessmentResult, Assessment, Subject).join(
        Assessment, Assessment.id == AssessmentResult.assessment_id
    ).join(Subject, Subject.id == Assessment.subject_id).filter(
        Assessment.school_id == sid, AssessmentResult.school_id == sid,
        Assessment.term_id == term.id, Assessment.is_published.is_(True)
    ):
        results[row[0].student_id].append(row)

    def score(enrollment):
        subjects, mean = summarize_results(results[enrollment.student_id], expected[enrollment.class_id], policy)
        return mean, policy.recommendation([s["percentage"] for s in subjects], mean)
    return score


def _workspace(db, sid, lock=False):
    def rows(model):
        query = db.query(model).filter_by(school_id=sid).order_by(model.id)
        return query.populate_existing().with_for_update() if lock else query

    school = db.query(School).filter_by(id=sid)
    if lock:
        school = school.populate_existing().with_for_update()
    config = configuration(school.one())
    years = sorted(rows(AcademicYear).all(), key=lambda y: y.start_date)
    current = [y for y in years if y.is_current and not y.is_closed]
    if len(current) != 1:
        raise HTTPException(409, "Activate one outgoing academic year before planning rollover.")
    source = current[0]
    target = next((y for y in years if y.start_date > source.end_date and not y.is_closed), None)
    if not target:
        raise HTTPException(409, "Save the next academic year and its terms for later in Calendar.")
    terms = sorted(rows(AcademicTerm).filter(AcademicTerm.academic_year_id.in_(
        [source.id, target.id])).all(), key=lambda t: t.start_date)
    past = [t for t in terms if t.academic_year_id == source.id]
    future = [t for t in terms if t.academic_year_id == target.id]
    if not past or not future or any(t.is_closed for t in future):
        raise HTTPException(409, "Check both calendars. The next year needs unopened terms.")
    today = school_today(db, sid)
    blockers = []
    if today < target.start_date:
        blockers.append(f"Finalisation opens on {target.start_date}.")
    if today > future[0].end_date:
        blockers.append("The first term has already ended. Review the calendar.")
    if rows(Assessment).filter_by(academic_year_id=source.id, is_locked=False).first():
        blockers.append("Publish and lock all assessments in the outgoing year.")
    links = {l.class_id: l for l in rows(SchoolClass).all()}
    active = rows(StudentEnrollment).filter_by(is_current=True).all()
    rooms = {c.id: dict(id=c.id, name=f"{g.name} · {c.name}", grade=g.id, capacity=links[c.id].capacity,
                        reserved=0) for c, g in db.query(Class, Grade).join(Grade, Grade.id == Class.grade_id)
             .filter(Class.id.in_(links.keys())).order_by(Grade.name, Class.name, Class.id)}
    if len({e.student_id for e in active}) != len(active):
        raise HTTPException(409, "Resolve duplicate current placements before rollover.")
    for scheduled in rows(StudentEnrollment).filter_by(
            status="scheduled", academic_year_id=target.id).all():
        if scheduled.class_id not in rooms:
            raise HTTPException(409, "Check scheduled admissions before rollover.")
        rooms[scheduled.class_id]["reserved"] += 1
    outgoing = []
    for e in active:
        if e.class_id not in rooms or e.status != "active":
            raise HTTPException(409, "Resolve inactive or unallocated current placements first.")
        if e.academic_year_id == target.id:
            rooms[e.class_id]["reserved"] += 1
        elif e.academic_year_id in (source.id, None) and (not e.start_date or e.start_date <= source.end_date):
            outgoing.append(e)
        else:
            raise HTTPException(409, "Resolve current placements outside the two selected years.")
    ids = [e.student_id for e in outgoing]
    if db.query(StudentTransfer).filter(StudentTransfer.source_school_id == sid,
        StudentTransfer.student_id.in_(ids), StudentTransfer.status.in_(["released","under_review"])).first():
        blockers.append("Resolve outstanding outgoing transfers.")
    identities = {s.id: (s.admission_number, f"{p.first_name} {p.last_name}" if p else s.admission_number)
                  for s, p in db.query(Student, Person).outerjoin(Person, Person.id == Student.id)
                  .filter(Student.id.in_(ids))}
    score = _scores(db, sid, past[-1], config.rules)
    learners = []
    for e in outgoing:
        mean, decision = score(e)
        number, name = identities[e.student_id]
        learners.append(dict(enrollment=e.id, student=e.student_id, room=e.class_id, name=name,
                             number=number, mean=mean, recommendation=decision))
    data = dict(final_id=past[-1].id, first_id=future[0].id, school_id=sid, source=source.id, target=target.id, year=source.name, next_year=target.name,
                end=source.end_date, start=target.start_date, final_term=past[-1].name,
                first_term=future[0].name, revision=config.revision, learners=learners,
                rooms=list(rooms.values()), blockers=blockers)
    return data, source, target, past, future[0], outgoing


@router.get("")
def workspace(db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    return _workspace(db, context.school_id)[0]


def _review(data, plan):
    if (plan.school_id, plan.source, plan.target) != (data["school_id"], data["source"], data["target"]):
        raise HTTPException(409, "School or calendar changed. Reload year-end.")
    choices = {c.enrollment: c for c in plan.decisions}
    if len(choices) != len(plan.decisions) or set(choices) != {l["enrollment"] for l in data["learners"]}:
        raise HTTPException(409, "Review every current learner exactly once. Reload if the roster changed.")
    rooms = {r["id"]: r for r in data["rooms"]}
    counts = Counter(c.action for c in choices.values())
    placements = Counter(c.destination for c in choices.values())
    overrides = 0
    for learner in data["learners"]:
        c = choices[learner["enrollment"]]
        if c.action == "graduate":
            if c.destination is not None:
                raise HTTPException(422, "Graduates cannot be allocated a class.")
        else:
            if c.destination not in rooms:
                raise HTTPException(422, "Choose a destination in this school.")
            same = rooms[c.destination]["grade"] == rooms[learner["room"]]["grade"]
            if same != (c.action == "repeat"):
                raise HTTPException(422, "Repeat in the same grade or promote to a different grade.")
        recommendation = learner["recommendation"]
        if recommendation and ((recommendation == "Eligible") == (c.action == "repeat")
                               or recommendation == "Incomplete"):
            overrides += 1
    if overrides and len(plan.reason) < 3:
        raise HTTPException(422, "Give a reason for overrides or incomplete results.")
    allocations = []
    for room in rooms.values():
        total = placements[room["id"]] + room["reserved"]
        if total > room["capacity"]:
            raise HTTPException(409, f'{room["name"]} has {total} learners for {room["capacity"]} places.')
        if total:
            allocations.append(dict(room=room["name"], total=total, capacity=room["capacity"]))
    # Store identifiers and reviewed values, never a redundant copy of names or admission numbers.
    state = {k: v for k, v in data.items() if k not in ("learners", "blockers")}
    state["roster"] = [{k:v for k,v in learner.items() if k not in ("name","number")}
                       for learner in data["learners"]]
    return jsonable_encoder(dict(plan=plan, state=state, counts=dict(counts), allocations=allocations,
                                 overrides=overrides))


@router.post("/preview")
def preview(plan: Plan, db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    data = _workspace(db, context.school_id)[0]
    review = _review(data, plan)
    key = record(db, context.school_id, context.user_id, "year_end.preview", review)
    db.commit()
    return dict(preview=key, workspace=data, blockers=data["blockers"], counts=review["counts"],
                allocations=review["allocations"], overrides=review["overrides"])


@router.get("/history")
def history(db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    return db.execute(text("""SELECT id, created_at, action, details->'plan' AS plan,
        details->'counts' AS counts, details->>'year' AS year, details->>'next_year' AS next_year
        FROM tutor_access_log WHERE school_id=:sid AND
        (action='year_end.complete' OR id=(SELECT id FROM tutor_access_log
            WHERE school_id=:sid AND actor_id=:actor AND action='year_end.preview'
            ORDER BY created_at DESC, id DESC LIMIT 1))
        ORDER BY created_at DESC, id DESC"""),
        {"sid":context.school_id, "actor":context.user_id}).mappings().all()


@router.post("/complete")
def complete(payload: Confirm, db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    sid = context.school_id
    if payload.school_id != sid:
        raise HTTPException(409, "School changed. Reload year-end.")
    previous = db.execute(text("""SELECT details FROM tutor_access_log WHERE id=:id AND
        school_id=:sid AND actor_id=:actor AND action='year_end.preview'"""),
        {"id":payload.preview, "sid":sid, "actor":context.user_id}).scalar_one_or_none()
    if not previous:
        raise HTTPException(404, "Preview not found for this administrator and school.")
    plan = Plan.model_validate(previous["plan"])
    data, source, target, past, first, outgoing = _workspace(db, sid, lock=True)
    if data["blockers"]:
        raise HTTPException(409, " ".join(data["blockers"]))
    if _review(data, plan) != previous:
        raise HTTPException(409, "The reviewed information changed. Reload and preview again.")
    choices = {c.enrollment:c for c in plan.decisions}
    graduated = []
    for old in outgoing:
        c = choices[old.id]
        old.is_current = False
        old.end_date = source.end_date
        old.academic_year_id, old.academic_year = source.id, source.name
        old.status = "graduated" if c.action == "graduate" else "completed"
        if c.action == "graduate":
            graduated.append(old.student_id)
    db.query(SchoolMembership).filter(SchoolMembership.school_id == sid,
        SchoolMembership.user_id.in_(graduated), SchoolMembership.role.in_(["student","prefect"])
    ).update({"is_active":False}, synchronize_session="fetch")
    source.is_closed, source.is_current = True, False
    for term in past:
        term.is_closed, term.is_current = True, False
    db.flush()
    for old in outgoing:
        c = choices[old.id]
        if c.destination:
            db.add(StudentEnrollment(school_id=sid, student_id=old.student_id, class_id=c.destination,
                start_date=target.start_date, academic_year_id=target.id, academic_year=target.name,
                term_id=first.id, term=first.name, status="active", is_current=True))
    target.is_current = first.is_current = True
    receipt = dict(year=source.name, next_year=target.name, counts=previous["counts"],
                   preview=str(payload.preview), plan=previous["plan"])
    key = record(db, sid, context.user_id, "year_end.complete", receipt)
    db.commit()
    return {**receipt, "id":key}


@router.get("/history/{entry_id}/pdf")
def register_pdf(entry_id: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    from utils.school_pdf import document

    sid = context.school_id
    state = db.execute(text("""SELECT p.details FROM tutor_access_log c JOIN tutor_access_log p
        ON p.id=CAST(c.details->>'preview' AS uuid) AND p.school_id=c.school_id
        WHERE c.id=:id AND c.school_id=:sid AND c.action='year_end.complete'
        AND p.action='year_end.preview'"""), {"id":entry_id,"sid":sid}).scalar_one_or_none()
    if not state:
        raise HTTPException(404, "Completed rollover not found.")
    review = state["state"]
    rooms = {r["id"]:r["name"] for r in review["rooms"]}
    choices = {c["enrollment"]:c for c in state["plan"]["decisions"]}
    ids = [UUID(l["student"]) for l in review["roster"]]
    people = {str(s.id):(s.admission_number, f"{p.first_name} {p.last_name}" if p else "")
              for s,p in db.query(Student, Person).outerjoin(Person, Person.id == Student.id)
              .filter(Student.id.in_(ids))}
    lines = [("Total learners", len(ids))]
    for learner in review["roster"]:
        action = choices[learner["enrollment"]]
        number, name = people.get(learner["student"], ("Archived learner", ""))
        destination = rooms.get(action["destination"], "Leaving school")
        lines.append((f'{number} {name} / {rooms[learner["room"]]} to {destination}',
                      action["action"].title()))
    return document(db.get(School,sid), "Year-end register",
                    f'{review["year"]} to {review["next_year"]}', lines, f"year-end-{entry_id}")
