"""School launch criteria and evidence. Only references go in the audit log."""
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, model_validator
from sqlalchemy import text

from database.multi_tenant_school_management.models import SchoolMembership, User
from routes import records
from routes.finance_management.planning import Fields, Label
from routes.workspace_access import STAFF_ROLES, record
from utils.school_date import school_today


class Controls(Fields):
    target: date | None = None
    lesson: str = Field(default="",max_length=4000)
    training: Label | None = None
    roles: list[str] = Field(default_factory=list, max_length=100)
    recovery_days: int | None = Field(default=None, ge=1, le=3650)
    restore_minutes: int | None = Field(default=None, ge=1, le=525600)
    import_fields: list[UUID] = Field(default_factory=list, max_length=150)
    batch_limit: int | None = Field(default=None, ge=1, le=500)

    @model_validator(mode="after")
    def validate_controls(self):
        if self.lesson and not self.training:
            raise ValueError("Select a topic and roles for this lesson.")
        if bool(self.roles) != bool(self.training) or not set(self.roles)<=set(STAFF_ROLES):
            raise ValueError("Provide a training topic and applicable staff roles together.")
        if bool(self.import_fields) != bool(self.batch_limit):
            raise ValueError("Choose fields and a batch size together to allow imports.")
        if self.restore_minutes and not self.recovery_days:
            raise ValueError("Specify the recovery test interval.")
        if any(len(v)!=len(set(v)) for v in [self.roles,self.import_fields]):
            raise ValueError("Remove duplicate entries.")
        return self


class Evidence(Fields):
    school_id: UUID
    revision: int
    kind: Literal["training","recovery"]
    reference: Label
    passed: bool
    member: UUID | None = None
    minutes: int | None = Field(default=None, ge=1, le=525600)


def fields(db, sid):
    return {str(f.id):f for f in records.settings(db,sid).fields
            if f.kind=="student" and not f.archived and f.format!="multiple"}


def readiness(db, sid, controls, plan):
    today = school_today(db,sid)
    allowed = fields(db,sid)
    events = db.execute(text("""SELECT details FROM tutor_access_log
        WHERE school_id=:sid AND action='rollout.evidence' AND details->>'plan'=:plan
        ORDER BY (details->>'sequence')::int DESC"""),dict(sid=sid,plan=str(plan))).scalars().all()
    latest = {}
    for event in events:
        latest.setdefault(event["member"] or "recovery",event)
    staff = []
    blockers = []
    if controls.roles:
        members = db.query(SchoolMembership, User.username).join(User,User.id==SchoolMembership.user_id).filter(
            SchoolMembership.school_id==sid,SchoolMembership.is_active,
            SchoolMembership.role.in_(controls.roles)).order_by(User.username,SchoolMembership.id)
        for m,name in members:
            proof = latest.get(str(m.id))
            passed = bool(proof and proof["passed"] and proof["role"]==m.role)
            staff.append(dict(id=str(m.id), name=name, role=m.role, passed=passed, proof=proof))
        missing = set(controls.roles)-{m["role"] for m in staff}
        if missing:
            blockers.append("No active staff for "+", ".join(sorted(missing)))
        pending = sum(not m["passed"] for m in staff)
        if pending:
            blockers.append(f"Training outstanding for {pending} staff.")
    recovery = latest.get("recovery")
    if controls.recovery_days:
        if not recovery or not recovery["passed"]:
            blockers.append("A successful restoration test is required.")
        elif today >= date.fromisoformat(recovery["day"])+timedelta(days=controls.recovery_days):
            blockers.append("Repeat the expired restoration test.")
        elif controls.restore_minutes and recovery["minutes"]>controls.restore_minutes:
            blockers.append("Restoration exceeded the school's time target.")
    if any(str(k) not in allowed for k in controls.import_fields):
        blockers.append("An import field changed. Review the plan.")
    return dict(today=str(today), roles=STAFF_ROLES, fields={k:f.label for k,f in allowed.items()},
                staff=staff, recovery=recovery, blockers=blockers, sequence=len(events),
                days_left=(controls.target-today).days if controls.target else None)


def log_evidence(db, ctx, cmd, state):
    ready = state["readiness"]
    member = next((m for m in ready["staff"] if m["id"]==str(cmd.member)),None)
    if cmd.kind=="training":
        if not member or cmd.minutes:
            raise HTTPException(422,"Choose a current member of the training group.")
    elif cmd.member or not cmd.minutes or not state["controls"]["recovery_days"]:
        raise HTTPException(422,"Enable recovery tests and enter the actual restoration time.")
    record(db,ctx.school_id,ctx.user_id,"rollout.evidence",dict(**cmd.model_dump(mode="json"),
        role=member["role"] if member else None, plan=state["plan"], day=ready["today"],sequence=ready["sequence"]+1))
    db.commit()
    return dict(saved=True)
