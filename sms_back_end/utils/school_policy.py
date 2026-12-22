"""School-owned operational rules. Empty options preserve pre-configuration behaviour."""
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from database.multi_tenant_school_management.models import School

KEY = "tutor_policy_v1"
Week = Annotated[list[Annotated[int, Field(strict=True, ge=1, le=7)]], Field(min_length=1, max_length=7)]


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Band(Fields):
    minimum: int = Field(strict=True, ge=0, le=100)
    label: str = Field(min_length=1, max_length=12, pattern=r"^[^\r\n]+$")


class Rules(Fields):
    attendance_days: Week
    exam_days: Week
    leave_limit: int | None = Field(strict=True, ge=1, le=366)
    grades: list[Band] = Field(max_length=20)
    report_title: str = Field(min_length=1, max_length=22, pattern=r"^[^\r\n]+$")
    report_note: str = Field(max_length=180, pattern=r"^[^\r\n]*$")

    @model_validator(mode="after")
    def validate_rules(self):
        for days in (self.attendance_days, self.exam_days):
            if len(set(days)) != len(days):
                raise ValueError("Choose each day once.")
        limits = [g.minimum for g in self.grades]
        if limits and (limits[0] != 0 or limits != sorted(set(limits))):
            raise ValueError("Start at zero and enter increasing grade thresholds.")
        if len({g.label.casefold() for g in self.grades}) != len(limits):
            raise ValueError("Give each grade a different label.")
        return self

    def grade(self, percentage):
        if percentage is not None:
            return next((g.label for g in reversed(self.grades) if percentage >= g.minimum), None)


class Configuration(Fields):
    school_id: UUID
    revision: int = Field(strict=True, ge=0)
    rules: Rules


def configuration(school):
    stored = (school.settings_json or {}).get(KEY)
    if stored is not None:
        return Configuration(school_id=school.id, **stored)
    week = list(range(1, 8))
    return Configuration(school_id=school.id, revision=0, rules=Rules(
        attendance_days=week, exam_days=week, leave_limit=None, grades=[],
        report_title="Term report", report_note=""))


def rules_for(db, sid):
    return configuration(db.get(School, sid)).rules


def check_attendance(db, sid, day):
    if day.isoweekday() not in rules_for(db, sid).attendance_days:
        raise HTTPException(422, "Attendance is disabled for this weekday in School Configurations.")
