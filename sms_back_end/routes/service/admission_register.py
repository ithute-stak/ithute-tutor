"""Validated, school-owned intake definitions. Answers follow the submitted question order."""
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def distinct(values, limit):
    return (all(0 < len(x) <= limit for x in values)
            and len({x.casefold() for x in values}) == len(values))


class Question(Fields):
    label: str = Field(min_length=1, max_length=120)
    kind: Literal["text", "choice", "date"]
    required: bool
    help: str = Field(default="", max_length=250)
    choices: list[str] = Field(default_factory=list, max_length=50)
    eligibility: dict[str, Literal["review", "block"]] = Field(default_factory=dict, max_length=50)

    @model_validator(mode="after")
    def check_choices(self):
        if (self.kind == "choice") != bool(self.choices) or not distinct(self.choices, 100):
            raise ValueError("Supply distinct options for choice questions only.")
        if self.eligibility:
            if not self.required or self.kind != "choice" or not self.eligibility.keys() <= set(self.choices):
                raise ValueError("Eligibility rules need a required choice question and existing options.")
            if all(self.eligibility.get(option) == "block" for option in self.choices):
                raise ValueError("Keep at least one option open for submission.")
        return self


class Register(Fields):
    id: UUID | None = None
    school_id: UUID
    revision: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=600)
    enabled: bool
    academic_year_id: UUID
    grade_ids: list[UUID] = Field(min_length=1)
    checklist: list[str] = Field(min_length=1, max_length=4)
    questions: list[Question] = Field(default_factory=list, max_length=30)
    opens: date | None = None
    closes: date | None = None
    capacity: int | None = Field(default=None, gt=0)
    min_age: int | None = Field(default=None, ge=0)
    max_age: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_register(self):
        if self.opens and self.closes and self.closes < self.opens:
            raise ValueError("Check the admission window.")
        if self.min_age is not None and self.max_age is not None and self.min_age > self.max_age:
            raise ValueError("Check the age range.")
        if len(set(self.grade_ids)) != len(self.grade_ids) or not distinct(self.checklist, 80):
            raise ValueError("Select distinct grades and documents.")
        if not distinct([q.label for q in self.questions], 120):
            raise ValueError("Question labels must be unique.")
        return self

    def open_on(self, day, received):
        return self.enabled and (not self.opens or self.opens <= day) and (
            not self.closes or day <= self.closes) and (not self.capacity or received < self.capacity)

    def validate_answers(self, form, start):
        dob = form.date_of_birth
        age = start.year - dob.year - ((start.month, start.day) < (dob.month, dob.day))
        if form.desired_grade_id not in self.grade_ids:
            raise HTTPException(422, "Grade unavailable for this register.")
        if (self.min_age is not None and age < self.min_age) or (self.max_age is not None and age > self.max_age):
            raise HTTPException(422, "The learner does not meet the age requirements at the start of this academic year.")
        if len(form.answers) != len(self.questions):
            raise HTTPException(422, "Check the register questions.")
        flags = []
        for index, (question, value) in enumerate(zip(self.questions, form.answers)):
            if not value and not question.required:
                continue
            if not value or len(value) > 500 or (question.kind == "choice" and value not in question.choices):
                raise HTTPException(422, "Check the answer for " + question.label)
            action = question.eligibility.get(value)
            if action == "block":
                raise HTTPException(422, "This answer does not meet the admission requirement for " + question.label)
            if action == "review":
                flags.append(index)
            if question.kind == "date":
                try:
                    if date.fromisoformat(value).isoformat() != value:
                        raise ValueError
                except ValueError:
                    raise HTTPException(422, "Check the date for " + question.label) from None
        return flags


def registers(db, sid):
    rows = db.execute(text("""SELECT r.id, r.revision, r.definition, coalesce(a.received,0) AS received
        FROM admission_registers r LEFT JOIN (
            SELECT intake->>'register_id' AS key, count(*) AS received
            FROM admission_applications WHERE school_id=:s AND intake->>'register_id' IS NOT NULL
            GROUP BY intake->>'register_id'
        ) a ON a.key=r.id::text WHERE r.school_id=:s ORDER BY lower(r.definition->>'name')"""), {"s": sid})
    return [(Register(id=rid, school_id=sid, revision=rev, **definition), count)
            for rid, rev, definition, count in rows]
