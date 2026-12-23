from utils.registration import permitted
from datetime import datetime, timezone
from decimal import Decimal
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import text
from utils.school_date import school_today
from utils.learning_access import LEARNERS, learner_access
from utils.lesson_search import passages
from routes.quiz import _record_mastery, _normalise
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import StudentEnrollment
from database.multi_tenant_school_management.models.tutor_completion import Assignment, Lesson, MasteryRecord, QuestionBankItem, StudyPlan
from database.session import get_db
from utils.school_context import SchoolContext, get_school_context

router = APIRouter(prefix="/tutor", tags=["Personal Tutor"])


def _profile(db, context, student_id):
    enrollment = learner_access(db, context, student_id)
    mastery = db.query(MasteryRecord).filter_by(
        school_id=context.school_id, student_id=student_id).all()
    topic_best: dict[tuple[str, str], MasteryRecord] = {}
    for record in mastery:
        key = (str(record.subject_id), record.topic_key)
        current = topic_best.get(key)
        if current is None or float(record.mastery_score or 0) > float(current.mastery_score or 0):
            topic_best[key] = record
    ordered = sorted(topic_best.values(), key=lambda item: float(item.mastery_score or 0))
    assignments = []
    if enrollment and enrollment.class_id:
        assignments = db.query(Assignment).filter(
            Assignment.school_id == context.school_id,
            Assignment.class_id == enrollment.class_id,
            Assignment.status == "published",
        ).order_by(Assignment.due_at.asc().nullslast()).limit(20).all()
    weak = [record for record in ordered if float(record.mastery_score or 0) < 70]
    return enrollment, ordered, assignments, weak


@router.get("/me")
def my_tutor(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    if context.role not in LEARNERS:
        raise HTTPException(status_code=403, detail="personal Tutor is a learner experience")
    return learner_tutor(context.user_id, db, context)


@router.get("/students/{student_id}")
def learner_tutor(student_id: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    enrollment, mastery, assignments, weak = _profile(db, context, student_id)
    return {
        "student_id": student_id,
        "current_school_id": context.school_id,
        "current_class_id": enrollment.class_id if enrollment else None,
        "mastery": mastery,
        "weak_topics": weak,
        "assignments": assignments,
        "recommended_modes": [
            {"mode": "revise", "reason": "Start with the lowest mastery topics."} if weak else {"mode": "practice", "reason": "Maintain current mastery with mixed practice."},
            {"mode": "homework", "reason": "Work through current school assignments."},
            {"mode": "quiz", "reason": "Use question-bank practice to produce new mastery evidence."},
        ],
    }


@router.post("/students/{student_id}/study-plan/auto")
def auto_study_plan(student_id: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    if context.role not in LEARNERS or context.user_id != student_id:
        raise HTTPException(403, "Generate a plan for your own enrolment")
    enrollment, mastery, assignments, weak = _profile(db, context, student_id)
    items = []
    for record in weak[:8]:
        items.append({
            "kind": "mastery",
            "subject_id": str(record.subject_id),
            "topic": record.topic_key,
            "current_mastery": float(record.mastery_score or 0),
            "target_mastery": 80,
            "action": "Revise the topic, work examples, then complete a short quiz.",
        })
    for assignment in assignments[:5]:
        items.append({
            "kind": "assignment",
            "assignment_id": str(assignment.id),
            "title": assignment.title,
            "due_at": assignment.due_at.isoformat() if assignment.due_at else None,
            "action": "Complete and submit before the deadline.",
        })
    if not items:
        raise HTTPException(409, "Complete practice or wait for new assignments before generating a plan")
    db.query(StudentEnrollment).filter_by(id=enrollment.id).with_for_update().one()
    db.query(StudyPlan).filter_by(school_id=context.school_id,student_id=student_id,
        reason="Generated from current school mastery and assignments.",status="active").update({"status":"archived"})
    plan = StudyPlan(
        school_id=context.school_id,
        student_id=student_id,
        title=f"Personal study plan — {datetime.now(timezone.utc).date().isoformat()}",
        reason="Generated from current school mastery and assignments.",
        items=items,
        status="active",
    )
    db.add(plan); db.commit(); db.refresh(plan); return plan


@router.get("/students/{student_id}/practice")
def practice_questions(
    student_id: UUID,
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    enrollment = learner_access(db, context, student_id)
    if context.role not in LEARNERS or student_id != context.user_id:
        raise HTTPException(403,"Only the learner may practise")
    used = set(db.execute(text("""SELECT question_id FROM tutor_practice
        WHERE school_id=:school AND student_id=:student AND practice_day=:day"""),
        dict(school=context.school_id,student=student_id,day=school_today(db,context.school_id))).scalars())
    history = db.execute(text("""SELECT q.subject_id, q.topic_key, count(*), count(*) FILTER (WHERE p.correct)
        FROM tutor_practice p JOIN question_bank_items q ON q.id=p.question_id AND q.school_id=p.school_id
        WHERE p.school_id=:school AND p.student_id=:student AND q.class_id=:room
        GROUP BY q.subject_id,q.topic_key"""),
        dict(school=context.school_id,student=student_id,room=enrollment.class_id))
    # Beta(1,1) prior prevents a single success from implying perfect mastery.
    predicted = {(subject,topic):(right+1)/(count+2) for subject,topic,count,right in history}
    records = db.query(MasteryRecord).filter_by(school_id=context.school_id,student_id=student_id)
    for r in records:
        predicted.setdefault((r.subject_id,r.topic_key),float(r.mastery_score)/100)
    available = _practice_bank(db,context,enrollment).order_by(QuestionBankItem.created_at.desc()).all()
    selected = sorted((q for q in available if q.id not in used),
        key=lambda q:predicted.get((q.subject_id,q.topic_key),0.5))[:limit]
    return [dict(id=q.id,subject_id=q.subject_id,topic_key=q.topic_key,prompt=q.prompt,
                 question_type=q.question_type,choices=q.choices,points=q.points) for q in selected]


def _practice_bank(db,context,enrollment):
    if not enrollment.class_id:
        raise HTTPException(409,"A class placement is required")
    return db.query(QuestionBankItem).filter_by(school_id=context.school_id,
        class_id=enrollment.class_id,status="active",assessment_id=None).filter(
        permitted(db, enrollment, QuestionBankItem.subject_id),
        QuestionBankItem.question_type.in_(("multiple_choice","true_false","short_answer")),
        QuestionBankItem.topic_key.isnot(None),
        QuestionBankItem.correct_answer.isnot(None),
        text("question_bank_items.correct_answer::text <> 'null'"))


class Prompt(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    text: str = Field(min_length=1,max_length=500)


def _own(db,context):
    if context.role not in LEARNERS:
        raise HTTPException(403,"This is a learner activity")
    return learner_access(db,context,context.user_id)


@router.post("/practice/{question_id}/answer")
def answer(question_id: UUID, payload: Prompt, db: Session=Depends(get_db),
           context: SchoolContext=Depends(get_school_context)):
    enrollment = _own(db,context)
    db.query(StudentEnrollment).filter_by(id=enrollment.id).with_for_update().one()
    q = _practice_bank(db,context,enrollment).filter_by(id=question_id).first()
    if not q:
        raise HTTPException(404,"Practice question unavailable")
    if q.choices and payload.text not in q.choices:
        raise HTTPException(422,"Choose one available response")
    correct = _normalise(payload.text) == _normalise(q.correct_answer)
    inserted = db.execute(text("""INSERT INTO tutor_practice(school_id,student_id,question_id,practice_day,correct)
        VALUES(:school,:student,:question,:day,:correct) ON CONFLICT DO NOTHING"""),
        dict(school=context.school_id,student=context.user_id,question=q.id,
             day=school_today(db,context.school_id),correct=correct))
    if not inserted.rowcount:
        raise HTTPException(409,"Already practised today. Choose another question.")
    _record_mastery(db,school_id=context.school_id,student_id=context.user_id,question=q,
                    awarded=q.points if correct else Decimal(0),evidence=f"practice:{q.id}")
    result = dict(correct=correct,explanation=q.explanation,topic=q.topic_key)
    db.commit()
    return result


@router.post("/ask")
def ask(payload: Prompt, db: Session=Depends(get_db), context: SchoolContext=Depends(get_school_context)):
    learner = _own(db,context)
    lessons = db.query(Lesson).filter_by(school_id=context.school_id,class_id=learner.class_id,
        status="published").order_by(Lesson.created_at.desc()).limit(100).all()
    return {"sources":passages(lessons,payload.text)}
