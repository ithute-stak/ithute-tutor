"""Self-reported lesson progress is independent of formal marks."""
from collections import defaultdict
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import StudentEnrollment, Student, Person
from database.multi_tenant_school_management.models.tutor_completion import Lesson
from database.session import get_db
from routes.lms import WRITERS, _teacher_profile_id
from routes.workspace_access import record
from utils.learning_access import LEARNERS, TEACHERS, require_course, learner_access
from utils.registration import excluded_placements, selected
from utils.school_context import SchoolContext, require_school_roles
from utils.school_policy import rules_for

router = APIRouter(prefix="/lms/paths", tags=["Learning paths"])
staff = require_school_roles(*WRITERS)
learner = require_school_roles(*LEARNERS)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    school_id: UUID
    id: UUID
    revision: int = Field(ge=1)


class Path(Command):
    id: UUID | None = None
    revision: int = Field(default=0, ge=0)
    room: UUID
    subject: UUID
    title: str = Field(min_length=2, max_length=200)
    published: bool
    ordered: bool
    steps: list[UUID] = Field(min_length=1)


class Completion(Command):
    placement: UUID
    lesson: UUID


def available(db, ctx, room, subject, status="published"):
    lessons = db.query(Lesson).filter_by(school_id=ctx.school_id, class_id=room,
                                         subject_id=subject, status=status)
    if ctx.role in TEACHERS:
        lessons = lessons.filter_by(teacher_id=_teacher_profile_id(db, ctx))
    return lessons.order_by(Lesson.sequence, Lesson.title).all()


def progress(db, school, ids, placements):
    done = defaultdict(set)
    if ids and placements:
        for row in db.execute(text("""SELECT path,placement,lesson FROM lesson_progress
            WHERE school_id=:school AND path=ANY(:ids) AND placement=ANY(:placements)"""),
            dict(school=school, ids=ids, placements=placements)):
            done[row.path, row.placement].add(row.lesson)
    return done


@router.get("/manage")
def manage(room: UUID, subject: UUID, db: Session = Depends(get_db), ctx: SchoolContext = Depends(staff)):
    sid = ctx.school_id
    require_course(db, ctx, room, subject)
    rules = rules_for(db, sid)
    teacher = ctx.role in TEACHERS
    if not rules.learning_paths or (teacher and not rules.teacher_paths):
        return dict(enabled=False)
    paths = db.execute(text("""SELECT id,title,steps,ordered,published,revision FROM learning_paths
        WHERE school_id=:sid AND room=:room AND subject=:subject AND (:manager OR owner_id=:actor)
        ORDER BY title,id"""), dict(sid=sid, room=room, subject=subject, manager=not teacher,
                                    actor=ctx.user_id)).mappings().all()
    roster = db.query(StudentEnrollment.id, Person.first_name, Person.last_name, Student.admission_number
        ).join(Student, Student.id == StudentEnrollment.student_id).join(Person, Person.id == Student.id
        ).filter(StudentEnrollment.school_id == sid, StudentEnrollment.class_id == room,
                 StudentEnrollment.is_current.is_(True), StudentEnrollment.status == "active"
        ).order_by(Person.last_name, Person.first_name).all()
    excluded = excluded_placements(db, sid, [p.id for p in roster], subject)
    people = [p for p in roster if p.id not in excluded]
    done = progress(db, sid, [p.id for p in paths], [p.id for p in people])
    return dict(enabled=True, lessons=[dict(id=l.id, title=l.title) for l in available(db, ctx, room, subject)],
                drafts=[dict(id=l.id, title=l.title) for l in available(db, ctx, room, subject, "draft")] if teacher else [],
                paths=[dict(p, progress=[dict(name=f"{s.first_name} {s.last_name}", number=s.admission_number,
                            count=len(done[p.id, s.id].intersection(p.steps))) for s in people]) for p in paths])


@router.put("")
def save(data: Path, db: Session = Depends(get_db), ctx: SchoolContext = Depends(staff)):
    sid = ctx.school_id
    rules = rules_for(db, sid)
    if data.school_id != sid or not rules.learning_paths or (ctx.role in TEACHERS and not rules.teacher_paths):
        raise HTTPException(403, "Learning path editing is unavailable")
    require_course(db, ctx, data.room, data.subject)
    valid = {l.id for l in available(db, ctx, data.room, data.subject)}
    if len(set(data.steps)) != len(data.steps) or not valid.issuperset(data.steps):
        raise HTTPException(422, "Choose distinct published lessons for this course")
    args = dict(data.model_dump(), actor=ctx.user_id, manager=ctx.role not in TEACHERS)
    if data.id is None and data.revision == 0:
        args["id"] = uuid4()
        db.execute(text("""INSERT INTO learning_paths
            (school_id,id,owner_id,room,subject,title,ordered,published,steps,revision)
            VALUES (:school_id,:id,:actor,:room,:subject,:title,:ordered,:published,:steps,1)"""), args)
    else:
        changed = db.execute(text("""UPDATE learning_paths SET title=:title,ordered=:ordered,
            published=:published,steps=:steps,revision=revision+1
            WHERE school_id=:school_id AND id=:id AND room=:room AND subject=:subject
            AND revision=:revision AND (:manager OR owner_id=:actor)"""), args)
        if not changed.rowcount:
            raise HTTPException(409, "Path changed or unavailable. Refresh before editing.")
    record(db, sid, ctx.user_id, "learning_path_saved",
           dict(id=str(args["id"]), revision=data.revision+1, published=data.published))
    db.commit()
    return dict(id=args["id"], revision=data.revision+1)


def visible(db, ctx, placement, path_id=None):
    subjects = selected(db, placement)
    query = """SELECT id,subject,title,steps,ordered,revision FROM learning_paths
        WHERE school_id=:sid AND room=:room AND published """
    query += "AND id=:path FOR SHARE" if path_id else "ORDER BY title,id"
    paths = db.execute(text(query), dict(sid=ctx.school_id, room=placement.class_id, path=path_id)).mappings()
    live = dict(db.query(Lesson.id, Lesson.subject_id).filter_by(
        school_id=ctx.school_id, class_id=placement.class_id, status="published").all())
    return [p for p in paths if (subjects is None or p.subject in subjects)
            and all(live.get(step) == p.subject for step in p.steps)]


@router.get("/mine")
def mine(db: Session = Depends(get_db), ctx: SchoolContext = Depends(learner)):
    if not rules_for(db, ctx.school_id).learning_paths:
        return dict(enabled=False)
    placement = learner_access(db, ctx, ctx.user_id)
    paths = visible(db, ctx, placement)
    done = progress(db, ctx.school_id, [p.id for p in paths], [placement.id])
    return dict(enabled=True, placement=placement.id, paths=[
        dict(p, done=[s for s in p.steps if s in done[p.id, placement.id]]) for p in paths])


@router.post("/complete")
def complete(data: Completion, db: Session = Depends(get_db), ctx: SchoolContext = Depends(learner)):
    if data.school_id != ctx.school_id or not rules_for(db, ctx.school_id).learning_paths:
        raise HTTPException(403, "Learning paths unavailable")
    placement = learner_access(db, ctx, ctx.user_id)
    paths = visible(db, ctx, placement, data.id)
    if not paths or data.placement != placement.id or data.revision != paths[0].revision:
        raise HTTPException(409, "Learning path changed. Refresh before continuing.")
    path = paths[0]
    if data.lesson not in path.steps:
        raise HTTPException(422, "Lesson unavailable")
    done = progress(db, ctx.school_id, [path.id], [placement.id])[path.id, placement.id]
    if path.ordered and data.lesson not in done and not done.issuperset(path.steps[:path.steps.index(data.lesson)]):
        raise HTTPException(409, "Complete earlier lessons first")
    db.execute(text("""INSERT INTO lesson_progress(school_id,path,placement,lesson)
        VALUES (:school_id,:id,:placement,:lesson) ON CONFLICT DO NOTHING"""), data.model_dump())
    db.commit()
    return dict(completed=True)
