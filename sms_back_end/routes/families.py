from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import (
    Parent, ParentStudent, SchoolMembership, StudentEnrollment, User, Notification,
)
from database.session import get_db
from routes.workspace_access import admins, lock_admins, record
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/families", tags=["Family access"])


class FamilyLink(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    student_id: UUID
    auth_user_id: UUID
    email: str = Field(min_length=3, max_length=254)
    role: Literal["parent", "guardian"]
    verified: Literal[True]


@router.get("")
def directory(db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    return [dict(id=link.id, name=user.username, email=user.email, student_id=link.student_id)
            for link, user in db.query(ParentStudent, User).join(User, User.id == ParentStudent.parent_id)
            .filter(ParentStudent.school_id == context.school_id).order_by(User.username)]


@router.post("", status_code=201)
def link_family(payload: FamilyLink, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    sid = context.school_id
    lock_admins(db, sid)
    if not db.query(StudentEnrollment).filter_by(school_id=sid, student_id=payload.student_id,
                                                is_current=True, status="active").with_for_update().first():
        raise HTTPException(404, "No current learner in this school")
    user = db.query(User).filter_by(auth_user_id=payload.auth_user_id).first()
    if (not user or user.email.casefold() != payload.email.casefold()
            or user.id in (context.user_id, payload.student_id) or user.role.value == "super_admin"):
        raise HTTPException(422, "Check the linked Tutor account and email")
    membership = db.query(SchoolMembership).filter_by(school_id=sid, user_id=user.id).first()
    if membership and (membership.role != payload.role or not membership.is_active):
        raise HTTPException(409, "An existing or suspended school role prevents linking")
    if not membership:
        db.add(SchoolMembership(school_id=sid, user_id=user.id, role=payload.role,
                                is_active=True, is_default=False))
    if db.query(ParentStudent).filter_by(school_id=sid,parent_id=user.id,student_id=payload.student_id).first():
        raise HTTPException(409, "Family already linked")
    db.execute(insert(Parent).values(id=user.id).on_conflict_do_nothing())
    link = ParentStudent(school_id=sid,parent_id=user.id,student_id=payload.student_id)
    db.add(link)
    db.flush()
    record(db, sid, context.user_id, "family.link", {"learner": str(payload.student_id)}, user.id)
    db.commit()
    return {"id":link.id}


@router.delete("/{link_id}")
def unlink(link_id: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    lock_admins(db, context.school_id)
    link = db.query(ParentStudent).filter_by(school_id=context.school_id, id=link_id).with_for_update().first()
    if not link:
        raise HTTPException(404, "Link not found")
    record(db, context.school_id, context.user_id, "family.remove", {"learner":str(link.student_id)}, link.parent_id)
    db.delete(link)
    db.commit()
    return {"removed":True}


class Notice(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    title: str = Field(min_length=2,max_length=100)
    message: str = Field(min_length=3,max_length=1500)
    audience: Literal["families","learners","staff","all"]


@router.post("/announcements", status_code=201)
def announce(payload: Notice, db: Session = Depends(get_db),
             context: SchoolContext = Depends(require_school_roles("school_admin","principal","vice_principal"))):
    sid = context.school_id
    audience = db.query(SchoolMembership.user_id).filter_by(school_id=sid,is_active=True)
    family = SchoolMembership.role.in_(["parent","guardian"])
    learner = SchoolMembership.role.in_(["student","prefect"])
    audience = audience.filter(
        ~family | SchoolMembership.user_id.in_(db.query(ParentStudent.parent_id).filter_by(school_id=sid))
        | SchoolMembership.user_id.in_(db.query(StudentEnrollment.scheduled_guardian_id).filter_by(
            school_id=sid, status="scheduled").filter(StudentEnrollment.scheduled_guardian_id.isnot(None))),
        ~learner | SchoolMembership.user_id.in_(db.query(StudentEnrollment.student_id).filter_by(
            school_id=sid, is_current=True, status="active")))
    if payload.audience == "families":
        audience = audience.filter(family)
    elif payload.audience == "learners":
        audience = audience.filter(SchoolMembership.role.in_(["student","prefect"]))
    elif payload.audience == "staff":
        audience = audience.filter(~SchoolMembership.role.in_(["student","prefect","parent","guardian"]))
    recipients = audience.distinct().all()
    if not recipients:
        raise HTTPException(409, "No active recipients in this group")
    db.add_all(Notification(school_id=sid,user_id=uid,channel="school",title=payload.title,
                            message=payload.message,event="school.announcement") for (uid,) in recipients)
    record(db,sid,context.user_id,"school.announcement",{"audience":payload.audience,"count":len(recipients)})
    db.commit()
    return {"recipients":len(recipients)}
