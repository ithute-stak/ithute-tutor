from utils.registration import permitted, includes
from datetime import datetime, timezone, timedelta
from decimal import ROUND_HALF_UP
from utils.school_policy import QuizPolicy, rules_for
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import StudentEnrollment
from database.multi_tenant_school_management.models.academic_core import Assessment, AssessmentResult
from database.multi_tenant_school_management.models.tutor_assessment import QuizAttempt, QuizResponse
from database.multi_tenant_school_management.models.tutor_completion import MasteryRecord, QuestionBankItem
from database.session import get_db
from routes.academic_core import assessment_teacher, editable_assessment, sync_grade
from utils.school_context import SchoolContext, get_school_context, require_school_roles
from utils.tutor_notifications import notify_user

router = APIRouter(prefix="/quiz", tags=["Online Assessment"])
ASSESSMENT_STAFF = ("school_admin", "principal", "vice_principal", "teacher", "class_teacher")
MANAGEMENT_ROLES = {"school_admin", "principal", "vice_principal"}


class AttemptSubmission(BaseModel):
    expired_only: bool = False
    version: int | None = None
    responses: dict[str, str | None] = Field(default_factory=dict)


class ManualMark(BaseModel):
    awarded_points: Decimal = Field(ge=0, decimal_places=2)


class QuizQuestionCreate(BaseModel):
    topic_key: str | None = Field(default=None, max_length=160)
    prompt: str = Field(min_length=2)
    question_type: Literal["multiple_choice", "true_false", "short_answer", "long_answer"] = "short_answer"
    choices: list[str] | None = None
    correct_answer: object | None = None
    points: Decimal = Field(default=Decimal("1"), gt=0, decimal_places=2)
    explanation: str | None = None


def _student_can_take(db: Session, context: SchoolContext, assessment: Assessment) -> bool:
    if context.role not in {"student","prefect"}:
        return False
    placement = db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == context.school_id,
        StudentEnrollment.student_id == context.user_id,
        StudentEnrollment.class_id == assessment.class_id,
        StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active",
    ).with_for_update().first()
    return placement is not None and placement.academic_year_id in (None, assessment.academic_year_id) and includes(db, placement, assessment.subject_id)



def _assert_can_manage_assessment(db: Session, context: SchoolContext, assessment: Assessment) -> None:
    if context.is_platform_admin or context.role in MANAGEMENT_ROLES:
        return
    teacher_id = assessment_teacher(db, context, assessment)
    if not teacher_id or assessment.teacher_id != teacher_id:
        raise HTTPException(status_code=403, detail="assessment is not assigned to this teacher")


def _question_total(db: Session, school_id: UUID, assessment_id: UUID) -> Decimal:
    value = db.query(func.coalesce(func.sum(QuestionBankItem.points), 0)).filter(
        QuestionBankItem.school_id == school_id,
        QuestionBankItem.assessment_id == assessment_id,
        QuestionBankItem.status == "active",
    ).scalar()
    return Decimal(str(value or 0))


def _safe_question(question: QuestionBankItem):
    return {
        "id": question.id,
        "topic_key": question.topic_key,
        "prompt": question.prompt,
        "question_type": question.question_type,
        "choices": question.choices,
        "points": question.points,
    }


def _normalise(value):
    if isinstance(value, str):
        return value.strip().casefold()
    if isinstance(value, list):
        return sorted(_normalise(item) for item in value)
    return value


def _record_mastery(
    db: Session,
    *,
    school_id: UUID,
    student_id: UUID,
    question: QuestionBankItem,
    awarded: Decimal,
    evidence: str,
) -> None:
    if not question.topic_key:
        return
    points = Decimal(str(question.points or 0))
    percent = Decimal("0") if points <= 0 else max(Decimal("0"), min(Decimal("100"), awarded / points * Decimal("100")))
    mastery = db.query(MasteryRecord).filter(
        MasteryRecord.school_id == school_id,
        MasteryRecord.student_id == student_id,
        MasteryRecord.subject_id == question.subject_id,
        MasteryRecord.topic_key == question.topic_key,
    ).first()
    if not mastery:
        mastery = MasteryRecord(
            school_id=school_id,
            student_id=student_id,
            subject_id=question.subject_id,
            topic_key=question.topic_key,
            mastery_score=percent,
            evidence_count=0,
        )
        db.add(mastery)
    else:
        old_count = mastery.evidence_count or 0
        old_score = Decimal(str(mastery.mastery_score or 0))
        mastery.mastery_score = ((old_score * old_count) + percent) / Decimal(str(old_count + 1))
    mastery.evidence_count = (mastery.evidence_count or 0) + 1
    mastery.last_evidence = evidence
    mastery.last_evidence_at = datetime.now(timezone.utc)
    db.flush()


def _open_quiz(db, context, assessment_id):
    item = editable_assessment(db, context, assessment_id)
    if item.is_locked:
        raise HTTPException(409, "Assessment results are locked")
    if item.is_published:
        raise HTTPException(409, "Published results are closed to quiz changes")
    return item


def policy(assessment):
    # Quizzes already open before rollout retain the former delivery rules.
    return QuizPolicy.model_validate(assessment.quiz_policy or {})


def history(db, assessment, student):
    return db.query(QuizAttempt).filter_by(school_id=assessment.school_id,
        assessment_id=assessment.id, student_id=student).order_by(QuizAttempt.started_at, QuizAttempt.id).all()


def eligible(rules, attempts):
    return (all(a.status == "graded" for a in attempts)
            and (rules.attempts is None or len(attempts) < rules.attempts)
            and not (rules.until_pass and any(a.passed for a in attempts)))


def grade(scores, basis):
    if basis == "first":
        return scores[0]
    if basis == "latest":
        return scores[-1]
    if basis == "best":
        return max(scores)
    return (sum(scores) / len(scores)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def finish(db, assessment, attempt):
    rules = policy(assessment)
    db.flush()
    scores = [a.score for a in history(db, assessment, attempt.student_id) if a.status == "graded"]
    attempt.grade_score = grade(scores, rules.basis)
    if rules.passing is not None:
        attempt.passed = attempt.grade_score * 100 >= rules.passing * attempt.max_score
    sync_grade(db, assessment, attempt.student_id, attempt.grade_score, "quiz")


def check_time(attempt):
    return attempt.deadline is not None and datetime.now(timezone.utc) >= attempt.deadline


def open_attempt(db, context, attempt_id):
    if context.role not in {"student","prefect"}:
        raise HTTPException(403, "Only learners can submit answers")
    query = db.query(QuizAttempt).filter_by(school_id=context.school_id, student_id=context.user_id,
                                           id=attempt_id, status="in_progress")
    row = query.first()
    if not row:
        raise HTTPException(409, "No open attempt. Refresh to see your submission.")
    assessment = _open_quiz(db, context, row.assessment_id)
    attempt = query.populate_existing().with_for_update().first()
    if not attempt:
        raise HTTPException(409, "Already submitted. Refresh to see your submission.")
    if not assessment.quiz_open or not _student_can_take(db, context, assessment):
        raise HTTPException(403, "This quiz is no longer available")
    return assessment, attempt


class Draft(BaseModel):
    version: int = Field(ge=0)
    responses: dict[UUID, str]


@router.put("/attempts/{attempt_id}/draft")
def save_draft(attempt_id: UUID, payload: Draft, db: Session = Depends(get_db),
               context: SchoolContext = Depends(get_school_context)):
    assessment, attempt = open_attempt(db, context, attempt_id)
    if attempt.draft_version != payload.version:
        raise HTTPException(409, "A newer draft exists. Reopen the quiz before continuing.")
    ids = {q.id for q in db.query(QuestionBankItem.id).filter_by(
        school_id=context.school_id, assessment_id=assessment.id, status="active")}
    if not ids.issuperset(payload.responses):
        raise HTTPException(422, "An answer does not belong to this quiz")
    if check_time(attempt):
        raise HTTPException(409, "Time expired. Only previously saved answers count.")
    attempt.draft = {str(k): v for k, v in payload.responses.items()}
    attempt.draft_version += 1
    version = attempt.draft_version
    db.commit()
    return dict(version=version)


@router.get("/available")
def available_quizzes(
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    if context.role not in {"student","prefect"}:
        raise HTTPException(status_code=403, detail="available quizzes are a learner view")
    enrollment = db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == context.school_id,
        StudentEnrollment.student_id == context.user_id,
        StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active",
    ).first()
    if not enrollment or enrollment.class_id is None:
        return []
    assessments = db.query(Assessment).filter(
        Assessment.school_id == context.school_id,
        Assessment.class_id == enrollment.class_id,
        permitted(db, enrollment, Assessment.subject_id),
        Assessment.quiz_open.is_(True), Assessment.is_published.is_(False),
        Assessment.is_locked.is_(False),
        Assessment.assessment_type.in_(["quiz", "test", "exam"]),
    ).order_by(Assessment.assessment_date.desc(), Assessment.created_at.desc()).all()
    result = []
    for assessment in assessments:
        if enrollment.academic_year_id not in (None, assessment.academic_year_id):
            continue
        question_count = db.query(QuestionBankItem).filter(
            QuestionBankItem.school_id == context.school_id,
            QuestionBankItem.assessment_id == assessment.id,
            QuestionBankItem.status == "active",
        ).count()
        if question_count == 0 or _question_total(db, context.school_id, assessment.id) != Decimal(str(assessment.max_score)):
            continue
        attempts = history(db, assessment, context.user_id)
        latest = attempts[-1] if attempts else None
        rules = policy(assessment)
        result.append({
            "id": assessment.id,
            "title": assessment.title,
            "assessment_type": assessment.assessment_type,
            "assessment_date": assessment.assessment_date,
            "max_score": assessment.max_score,
            "question_count": question_count,
            "policy": rules,
            "used": len(attempts),
            "can_start": eligible(rules, attempts),
            "attempt": latest,
        })
    return result


@router.get("/assessments/{assessment_id}")
def get_quiz(
    assessment_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    assessment = db.query(Assessment).filter(
        Assessment.id == assessment_id,
        Assessment.school_id == context.school_id,
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="assessment not found")
    if context.role in {"student","prefect"}:
        if not (assessment.quiz_open or assessment.is_published) or not _student_can_take(db, context, assessment):
            raise HTTPException(status_code=403, detail="assessment is not available to this learner")
        if assessment.is_published or assessment.is_locked:
            raise HTTPException(409, "This assessment has closed")
        if policy(assessment).minutes:
            attempts = history(db, assessment, context.user_id)
            if not attempts or attempts[-1].status != "in_progress" or check_time(attempts[-1]):
                raise HTTPException(409, "Start a timed attempt before viewing the questions")
    elif context.is_platform_admin or context.role in ASSESSMENT_STAFF:
        if context.role in {"teacher", "class_teacher"}:
            _assert_can_manage_assessment(db, context, assessment)
    else:
        raise HTTPException(status_code=403, detail="not permitted to view this online assessment")
    questions = db.query(QuestionBankItem).filter(
        QuestionBankItem.school_id == context.school_id,
        QuestionBankItem.assessment_id == assessment_id,
        QuestionBankItem.status == "active",
    ).order_by(QuestionBankItem.created_at.asc()).all()
    return {
        "assessment": {
            "id": assessment.id,
            "title": assessment.title,
            "assessment_type": assessment.assessment_type,
            "max_score": assessment.max_score,
        },
        "server_time": datetime.now(timezone.utc),
        "policy": policy(assessment) if assessment.quiz_open else rules_for(db, context.school_id).quizzes,
        "questions": [_safe_question(item) for item in questions],
    }


@router.post("/assessments/{assessment_id}/questions")
def add_quiz_question(
    assessment_id: UUID,
    payload: QuizQuestionCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ASSESSMENT_STAFF)),
):
    assessment = db.query(Assessment).filter(
        Assessment.id == assessment_id,
        Assessment.school_id == context.school_id,
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="assessment not found")
    _assert_can_manage_assessment(db, context, assessment)
    _open_quiz(db,context,assessment_id)
    if db.query(QuizAttempt).filter(QuizAttempt.assessment_id == assessment_id).first():
        raise HTTPException(status_code=409, detail="questions cannot change after learner attempts have started")
    if payload.question_type == "multiple_choice" and (not payload.choices or len(payload.choices) < 2):
        raise HTTPException(status_code=422, detail="multiple choice questions require at least two choices")
    if payload.question_type in {"multiple_choice", "true_false", "short_answer"} and payload.correct_answer is None:
        raise HTTPException(status_code=422, detail="auto-marked questions require a correct answer")
    projected = _question_total(db, context.school_id, assessment_id) + payload.points
    if projected > Decimal(str(assessment.max_score)):
        raise HTTPException(status_code=422, detail="question points would exceed the assessment maximum score")
    question = QuestionBankItem(
        school_id=context.school_id,
        subject_id=assessment.subject_id,
        class_id=assessment.class_id,
        assessment_id=assessment.id,
        **payload.model_dump(),
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    return question


@router.get("/assessments/{assessment_id}/attempts")
def assessment_attempts(
    assessment_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ASSESSMENT_STAFF)),
):
    assessment = db.query(Assessment).filter(
        Assessment.id == assessment_id,
        Assessment.school_id == context.school_id,
    ).first()
    if not assessment:
        raise HTTPException(status_code=404, detail="assessment not found")
    _assert_can_manage_assessment(db, context, assessment)
    questions = {
        item.id: item
        for item in db.query(QuestionBankItem).filter(
            QuestionBankItem.school_id == context.school_id,
            QuestionBankItem.assessment_id == assessment_id,
        ).all()
    }
    attempts = db.query(QuizAttempt).filter(
        QuizAttempt.school_id == context.school_id,
        QuizAttempt.assessment_id == assessment_id,
    ).order_by(QuizAttempt.submitted_at.desc().nullslast(), QuizAttempt.created_at.desc()).all()
    payload = []
    for attempt in attempts:
        responses = db.query(QuizResponse).filter(QuizResponse.attempt_id == attempt.id).all()
        payload.append({
            "id": attempt.id,
            "student_id": attempt.student_id,
            "status": attempt.status,
            "started_at": attempt.started_at,
            "timed_out": attempt.timed_out,
            "grade_score": attempt.grade_score,
            "passed": attempt.passed,
            "submitted_at": attempt.submitted_at,
            "score": attempt.score,
            "max_score": attempt.max_score,
            "responses": [
                {
                    "id": response.id,
                    "question_id": response.question_id,
                    "prompt": questions.get(response.question_id).prompt if questions.get(response.question_id) else "Question",
                    "question_type": questions.get(response.question_id).question_type if questions.get(response.question_id) else "unknown",
                    "points": questions.get(response.question_id).points if questions.get(response.question_id) else None,
                    "answer": response.answer,
                    "is_correct": response.is_correct,
                    "awarded_points": response.awarded_points,
                }
                for response in responses
            ],
        })
    return payload


@router.post("/assessments/{assessment_id}/attempts")
def start_attempt(
    assessment_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
    resume_id: UUID | None = None,
):
    assessment = _open_quiz(db, context, assessment_id)
    if not assessment.quiz_open or not _student_can_take(db, context, assessment):
        raise HTTPException(403, "Assessment is not available to this learner")
    if _question_total(db, context.school_id, assessment_id) != Decimal(str(assessment.max_score)):
        raise HTTPException(status_code=409, detail="online assessment is not fully configured for its maximum score")
    result = db.query(AssessmentResult).filter_by(school_id=context.school_id, assessment_id=assessment_id,
                                                  student_id=context.user_id).first()
    if result and result.grade_source != "quiz":
        raise HTTPException(409, "An existing mark or absence conflicts with this quiz")
    attempts = history(db, assessment, context.user_id)
    rules = policy(assessment)
    if resume_id and (not attempts or attempts[-1].id != resume_id or attempts[-1].status != "in_progress"):
        raise HTTPException(409, "This attempt has closed. Refresh to review the result.")
    if attempts and attempts[-1].status == "in_progress":
        if check_time(attempts[-1]):
            submit_attempt(attempts[-1].id, AttemptSubmission(), db, context)
            raise HTTPException(409, "Time expired. Refresh to see your submission.")
        return attempts[-1]
    if not eligible(rules, attempts):
        raise HTTPException(409, "This assessment has already been submitted or is awaiting a mark")
    now = datetime.now(timezone.utc)
    attempt = QuizAttempt(
        school_id=context.school_id,
        assessment_id=assessment_id,
        student_id=context.user_id,
        started_at=now,
        deadline=now + timedelta(minutes=rules.minutes) if rules.minutes else None,
        status="in_progress",
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return attempt


@router.post("/attempts/{attempt_id}/submit")
def submit_attempt(
    attempt_id: UUID,
    payload: AttemptSubmission,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    assessment, attempt = open_attempt(db, context, attempt_id)
    now = datetime.now(timezone.utc)
    attempt.timed_out = check_time(attempt)
    if payload.expired_only and not attempt.timed_out:
        raise HTTPException(409, "The timer is still running")
    if not attempt.timed_out and (payload.version or 0) != attempt.draft_version:
        raise HTTPException(409, "A newer draft exists. Reopen before submitting.")
    answers = (attempt.draft or {}) if attempt.timed_out else payload.responses
    questions = db.query(QuestionBankItem).filter(
        QuestionBankItem.school_id == context.school_id,
        QuestionBankItem.assessment_id == attempt.assessment_id,
        QuestionBankItem.status == "active",
    ).all()
    if not questions:
        raise HTTPException(status_code=409, detail="assessment has no active quiz questions")
    if sum((Decimal(str(item.points or 0)) for item in questions), Decimal("0")) != Decimal(str(assessment.max_score)):
        raise HTTPException(status_code=409, detail="online assessment score configuration changed; contact the teacher")

    total = Decimal("0")
    earned = Decimal("0")
    needs_review = False
    for question in questions:
        points = Decimal(str(question.points or 0))
        total += points
        answer = answers.get(str(question.id))
        awarded: Decimal | None = None
        correct_label = None
        if question.question_type in {"multiple_choice", "true_false", "short_answer"} and question.correct_answer is not None:
            correct = answer is not None and _normalise(answer) == _normalise(question.correct_answer)
            awarded = points if correct else Decimal("0")
            earned += awarded
            correct_label = "true" if correct else "false"
        else:
            needs_review = True
        db.add(QuizResponse(
            attempt_id=attempt.id,
            question_id=question.id,
            answer=answer,
            is_correct=correct_label,
            awarded_points=awarded,
        ))
        if awarded is not None:
            _record_mastery(
                db,
                school_id=context.school_id,
                student_id=context.user_id,
                question=question,
                awarded=awarded,
                evidence=f"quiz:{attempt.assessment_id}",
            )

    attempt.score = earned
    attempt.max_score = total
    attempt.draft = None
    attempt.submitted_at = attempt.deadline if attempt.timed_out else now
    attempt.status = "needs_review" if needs_review else "graded"
    if not needs_review:
        finish(db, assessment, attempt)
        notify_user(
            db,
            school_id=context.school_id,
            user_id=context.user_id,
            event="quiz.graded",
            title="Quiz graded",
            message=assessment.title,
            data={"assessment_id": str(assessment.id), "attempt_id": str(attempt.id)},
        )
    db.commit()
    db.refresh(attempt)
    return attempt


@router.put("/responses/{response_id}/mark")
def mark_response(
    response_id: UUID,
    payload: ManualMark,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ASSESSMENT_STAFF)),
):
    response = db.query(QuizResponse).join(QuizAttempt, QuizAttempt.id == QuizResponse.attempt_id).filter(
        QuizResponse.id == response_id,
        QuizAttempt.school_id == context.school_id,
    ).with_for_update().first()
    if not response:
        raise HTTPException(status_code=404, detail="quiz response not found")
    if response.awarded_points is not None:
        raise HTTPException(status_code=409, detail="quiz response has already been marked")

    attempt = db.get(QuizAttempt, response.attempt_id)
    if not attempt:
        raise HTTPException(status_code=404, detail="quiz attempt not found")
    assessment = _open_quiz(db,context,attempt.assessment_id)
    if not assessment or assessment.school_id != context.school_id:
        raise HTTPException(status_code=404, detail="assessment not found")
    _assert_can_manage_assessment(db, context, assessment)

    question = db.get(QuestionBankItem, response.question_id)
    if not question or question.school_id != context.school_id:
        raise HTTPException(status_code=404, detail="quiz question not found")
    points = Decimal(str(question.points or 0))
    if payload.awarded_points > points:
        raise HTTPException(status_code=422, detail="awarded points exceed question points")

    response.awarded_points = payload.awarded_points
    response.is_correct = "true" if payload.awarded_points == points else "false"
    _record_mastery(
        db,
        school_id=context.school_id,
        student_id=attempt.student_id,
        question=question,
        awarded=payload.awarded_points,
        evidence=f"quiz:{attempt.assessment_id}:manual",
    )
    db.flush()

    pending = db.query(QuizResponse).filter(
        QuizResponse.attempt_id == attempt.id,
        QuizResponse.awarded_points.is_(None),
    ).count()
    if pending == 0:
        rows = db.query(QuizResponse).filter(QuizResponse.attempt_id == attempt.id).all()
        attempt.score = sum((Decimal(str(row.awarded_points or 0)) for row in rows), Decimal("0"))
        attempt.status = "graded"
        attempt.submitted_at = attempt.submitted_at or datetime.now(timezone.utc)
        finish(db, assessment, attempt)
        notify_user(
            db,
            school_id=context.school_id,
            user_id=attempt.student_id,
            event="quiz.graded",
            title="Quiz graded",
            message=assessment.title,
            data={"assessment_id": str(assessment.id), "attempt_id": str(attempt.id)},
        )

    db.commit()
    db.refresh(response)
    return response


@router.post("/{assessment_id}/open")
def open_quiz(assessment_id: UUID, db: Session = Depends(get_db),
              context: SchoolContext = Depends(require_school_roles(*MANAGEMENT_ROLES))):
    assessment = _open_quiz(db, context, assessment_id)
    if assessment.assessment_type not in ("quiz", "test", "exam"):
        raise HTTPException(422, "Select a quiz, test or exam")
    if _question_total(db, context.school_id, assessment.id) != Decimal(str(assessment.max_score)):
        raise HTTPException(409, "Add questions worth the full assessment score before opening")
    if not assessment.quiz_open:
        assessment.quiz_policy = rules_for(db, context.school_id).quizzes.model_dump(mode="json")
    assessment.quiz_open = True
    db.commit()
    return {"opened": True}


def expire_due(db, sid):
    import logging
    due = db.query(QuizAttempt.id, QuizAttempt.student_id).filter_by(
        school_id=sid, status="in_progress").filter(QuizAttempt.deadline <= func.clock_timestamp()).all()
    for key, student in due:
        try:
            submit_attempt(key, AttemptSubmission(expired_only=True), db, SchoolContext(sid, "student", student))
        except HTTPException as exc:
            db.rollback()
            if not exc.detail.startswith(("No open attempt", "Already submitted")):
                logging.warning("Quiz expiry deferred for %s (%s)", key, exc.detail)
        except Exception:
            db.rollback()
            logging.exception("Could not close expired quiz %s", key)


def expire_schools():
    import logging
    from database.session import bind_school, SessionLocal
    from sqlalchemy import text
    with SessionLocal() as db:
        ids = db.scalars(text("SELECT id FROM schools WHERE is_active")).all()
    for sid in ids:
        try:
            with SessionLocal() as db:
                bind_school(db, sid)
                expire_due(db, sid)
        except Exception:
            logging.exception("Quiz expiry unavailable for school %s", sid)


@router.get("/skills")
def skills(room: UUID | None = None, subject: UUID | None = None, db: Session = Depends(get_db),
           context: SchoolContext = Depends(require_school_roles(*ASSESSMENT_STAFF, "student", "prefect"))):
    """Use published assessment evidence only. Practice and private drafts never contribute."""
    from collections import defaultdict
    from database.multi_tenant_school_management.models import Person, Student, Subject
    from utils.learning_access import require_course, learner_access
    from utils.registration import excluded_placements

    sid = context.school_id
    rules = rules_for(db, sid).portfolio
    if not rules.enabled:
        return dict(enabled=False, learners=[])
    own = context.role in ("student", "prefect")
    if own:
        placement = learner_access(db, context, context.user_id)
        room = placement.class_id
        subject = None
        people = [(placement, "My skills", None)]
    else:
        if not room or not subject:
            raise HTTPException(422, "Choose a class and subject")
        require_course(db, context, room, subject)
        roster = db.query(StudentEnrollment, Student, Person).join(
            Student, Student.id == StudentEnrollment.student_id).join(Person, Person.id == Student.id
            ).filter(StudentEnrollment.school_id == sid, StudentEnrollment.class_id == room,
                     StudentEnrollment.status == "active", StudentEnrollment.is_current.is_(True)
            ).order_by(Person.last_name, Person.first_name).all()
        excluded = excluded_placements(db, sid, [p.id for p, _, _ in roster], subject)
        people = [(p, f"{person.first_name} {person.last_name}", s.admission_number)
                  for p, s, person in roster if p.id not in excluded]
    evidence = defaultdict(list)
    query = db.query(QuizAttempt, Assessment, QuestionBankItem, QuizResponse, Subject.name
        ).select_from(QuizAttempt).join(Assessment, Assessment.id == QuizAttempt.assessment_id
        ).join(QuizResponse, QuizResponse.attempt_id == QuizAttempt.id
        ).join(QuestionBankItem, QuestionBankItem.id == QuizResponse.question_id
        ).join(Subject, Subject.id == Assessment.subject_id).filter(
            QuizAttempt.school_id == sid, QuizAttempt.status == "graded",
            QuizAttempt.student_id.in_([p.student_id for p, _, _ in people]),
            Assessment.school_id == sid, Assessment.is_published.is_(True), Assessment.class_id == room,
            QuestionBankItem.school_id == sid, QuestionBankItem.assessment_id == Assessment.id,
            QuestionBankItem.topic_key.isnot(None), QuizResponse.awarded_points.isnot(None))
    if subject:
        query = query.filter(Assessment.subject_id == subject)
    else:
        query = query.filter(permitted(db, placement, Assessment.subject_id))
    years = {p.student_id:p.academic_year_id for p, _, _ in people}
    for attempt, exam, question, response, name in query.order_by(QuizAttempt.started_at.desc(), QuestionBankItem.id):
        skill = question.topic_key.strip()
        if not skill or (rules.skills and skill not in rules.skills):
            continue
        if years[attempt.student_id] not in (None, exam.academic_year_id):
            continue
        evidence[attempt.student_id, name, skill].append(dict(
            sitting=attempt.id, quiz=exam.title, date=attempt.submitted_at, earned=response.awarded_points, total=question.points))
    grouped = defaultdict(list)
    for (student, name, skill), rows in evidence.items():
        # First group all questions tagged with this skill in a single sitting.
        sittings = defaultdict(list)
        for r in rows:
            sittings[r.pop("sitting")].append(r)
        def percentage(items):
            return 100 * sum(i["earned"] for i in items) / sum(i["total"] for i in items)
        chosen = rows
        if rules.basis == "latest":
            chosen = next(iter(sittings.values()))
        elif rules.basis == "best":
            chosen = max(sittings.values(), key=percentage)
        score = percentage(chosen).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        reached = None if rules.threshold is None else len(sittings) >= rules.minimum and score >= rules.threshold
        grouped[student].append(dict(subject=name, skill=skill, percent=score, achieved=reached,
                                     attempts=len(sittings), evidence=rows))
    return dict(enabled=True, policy=rules, learners=[
        dict(name=name, number=number, skills=grouped[p.student_id]) for p, name, number in people])
