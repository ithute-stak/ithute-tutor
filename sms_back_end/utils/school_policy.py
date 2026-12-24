"""School-owned operational rules. Empty options preserve pre-configuration behaviour."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from decimal import Decimal
from typing import Annotated, Literal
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


Percent = Annotated[int, Field(strict=True, ge=0, le=100)]
STANDARD_CATEGORIES = ("assignment", "quiz", "test", "project", "practical", "exam", "other")
Category = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[^\x00-\x1f]+$")]


class AssessmentCategory(Fields):
    name: Category
    exam_days: bool = False
    active: bool = True


class PeriodTemplate(Fields):
    name: str = Field(min_length=2,max_length=100)
    category: Category
    first_day: int = Field(ge=1, strict=True)
    last_day: int = Field(ge=1, strict=True)
    max_score: Decimal = Field(gt=0,max_digits=10,decimal_places=2)
    weight: Decimal = Field(gt=0,max_digits=7,decimal_places=4)



class Promotion(Fields):
    average: Percent
    pass_mark: Percent
    subjects: int = Field(strict=True, ge=1, le=100)
    compulsory: list[UUID] = Field(default_factory=list, max_length=100)
    all_subjects: bool = Field(default=False, strict=True)
    basis: Literal["final", "annual"] = "final"
    grade_order: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_choices(self):
        for choices in (self.compulsory, self.grade_order):
            if len(choices) != len(set(choices)):
                raise ValueError("Choose each subject and grade only once.")
        return self


class Holiday(Fields):
    name: str = Field(min_length=1, max_length=70)
    start: date
    end: date


class NumberFormat(Fields):
    prefix: str = Field(default="", max_length=12, pattern=r"^[A-Z0-9-]*$")
    year: bool = Field(default=True, strict=True)
    digits: int = Field(default=6, strict=True, ge=4, le=10)

    def stem(self, year):
        return self.prefix + (str(year) if self.year else "")


class ReportTemplate(Fields):
    template: Literal["standard", "detailed", "summary"] = "standard"
    signature: str = Field(default="", max_length=45, pattern=r"^[^\r\n]*$")
    report_title: str = Field(min_length=1, max_length=22, pattern=r"^[^\r\n]+$")
    report_note: str = Field(max_length=180, pattern=r"^[^\r\n]*$")


def validate_scale(bands):
    limits = [g.minimum for g in bands]
    if limits and (limits[0] != 0 or limits != sorted(set(limits))):
        raise ValueError("Start at zero and enter increasing grade thresholds.")
    if len({g.label.casefold() for g in bands}) != len(limits):
        raise ValueError("Give each grade a different label.")


class GradeRules(Fields):
    grades: list[Band] | None = Field(default=None, max_length=20)
    report: ReportTemplate | None = None
    # Null inherits. Manual promotion and empty weights explicitly opt out.
    promotion: Promotion | Literal["manual"] | None = None
    weights: dict[Category, Percent] | None = None

    @model_validator(mode="after")
    def validate_override(self):
        if self.grades is not None:
            validate_scale(self.grades)
        if isinstance(self.promotion, Promotion) and self.promotion.grade_order:
            raise ValueError("Grade order is a school-wide setting.")
        if self.weights and sum(self.weights.values()) != 100:
            raise ValueError("Assessment percentages must total 100 for each grade.")
        return self


class PointBand(Fields):
    minimum: Percent
    points: Decimal = Field(ge=0, max_digits=7, decimal_places=3)


class CreditPolicy(Fields):
    pass_mark: Percent
    default: int = Field(strict=True, ge=0)
    subjects: dict[UUID, Annotated[int, Field(strict=True, ge=0)]] = Field(default_factory=dict)
    programme: bool = False


class AttendancePolicy(Fields):
    weight: int = Field(strict=True, gt=0, lt=100)
    late: Percent
    excused: Percent | None = None


class Gradebook(Fields):
    moderation: Literal["off", "manager", "independent"] = "off"
    overrides: bool = False
    pass_mark: Percent | None = None
    gpa: list[PointBand] = Field(default_factory=list)
    credits: CreditPolicy | None = None
    attendance: AttendancePolicy | None = None

    @model_validator(mode="after")
    def validate_points(self):
        if self.gpa and (self.gpa[0].minimum != 0 or any(
                a.minimum >= b.minimum or a.points > b.points for a,b in zip(self.gpa,self.gpa[1:]))):
            raise ValueError("Start GPA at zero percent and order the thresholds and points.")
        return self


class QuizPolicy(Fields):
    minutes: int | None = Field(default=None, ge=1, le=525600)
    attempts: int | None = Field(default=1, ge=1, le=10000)
    passing: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    until_pass: bool = False
    basis: Literal["first", "latest", "best", "average"] = "latest"

    @model_validator(mode="after")
    def threshold_required(self):
        if self.until_pass and self.passing is None:
            raise ValueError("Set a passing mark to stop retakes after a pass")
        return self


class PortfolioPolicy(Fields):
    enabled: bool = False
    threshold: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    minimum: int = Field(default=1, ge=1)
    basis: Literal["all", "latest", "best"] = "all"
    skills: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_skills(self):
        if len(set(self.skills)) != len(self.skills):
            raise ValueError("Use unique skill names")
        return self


class Rules(ReportTemplate):
    quizzes: QuizPolicy = Field(default_factory=QuizPolicy)
    portfolio: PortfolioPolicy = Field(default_factory=PortfolioPolicy)
    learning_paths: bool = False
    teacher_paths: bool = False
    gradebook: Gradebook = Field(default_factory=Gradebook)
    categories: list[AssessmentCategory] = Field(default_factory=list)
    periods: list[PeriodTemplate] = Field(default_factory=list)

    def available_categories(self):
        return [*STANDARD_CATEGORIES, *(c.name for c in self.categories if c.active)]

    def uses_exam_days(self, category):
        return category=="exam" or any(c.name==category and c.exam_days for c in self.categories)

    restrict_holiday_attendance: bool = Field(default=True, strict=True)
    restrict_holiday_assessments: bool = Field(default=True, strict=True)
    grade_rules: dict[UUID, GradeRules] = Field(default_factory=dict)
    promotion: Promotion | None = None
    weights: dict[Category, Percent] = Field(default_factory=dict)
    holidays: list[Holiday] = Field(default_factory=list, max_length=250)
    numbering: NumberFormat = Field(default_factory=NumberFormat)

    attendance_days: Week
    exam_days: Week
    leave_limit: int | None = Field(strict=True, ge=1, le=366)
    grades: list[Band] = Field(max_length=20)

    @model_validator(mode="after")
    def validate_rules(self):
        names = set(STANDARD_CATEGORIES)
        folded = names | {"__proto__", "constructor", "prototype"}
        for category in self.categories:
            if category.name.casefold() in folded:
                raise ValueError("Choose a distinct assessment category name.")
            folded.add(category.name.casefold())
            names.add(category.name)
        for weights in [self.weights, *(r.weights for r in self.grade_rules.values())]:
            if weights and not names.issuperset(weights):
                raise ValueError("Use categories from this school for assessment weights.")
        templates = set()
        for period in self.periods:
            if period.name.casefold() in templates or period.first_day > period.last_day:
                raise ValueError("Check period names and start and end days.")
            if period.category not in self.available_categories():
                raise ValueError("Choose an active category for each period.")
            templates.add(period.name.casefold())
        if self.weights and sum(self.weights.values()) != 100:
            raise ValueError("Assessment percentages must total 100.")
        last = None
        for holiday in sorted(self.holidays, key=lambda h: h.start):
            if holiday.start > holiday.end or (last and holiday.start <= last):
                raise ValueError("Check holiday dates and remove overlaps.")
            last = holiday.end
        for days in (self.attendance_days, self.exam_days):
            if len(set(days)) != len(days):
                raise ValueError("Choose each day once.")
        validate_scale(self.grades)
        return self

    def for_grade(self, grade_id):
        custom = self.grade_rules.get(grade_id)
        if custom is None:
            return self
        changes = {}
        if custom.grades is not None:
            changes["grades"] = custom.grades
        if custom.report is not None:
            changes.update(custom.report.model_dump())
        if custom.promotion is not None:
            changes["promotion"] = None if custom.promotion == "manual" else custom.promotion
        if custom.weights is not None:
            changes["weights"] = custom.weights
        return self.model_copy(update=changes)

    def check_day(self, day, *, attendance=False):
        restricted = self.restrict_holiday_attendance if attendance else self.restrict_holiday_assessments
        if not restricted:
            return
        for holiday in self.holidays:
            if holiday.start <= day <= holiday.end:
                raise HTTPException(422, f"School holiday: {holiday.name}. Choose another date.")

    def percentage(self, categories):
        if not self.weights:
            possible = sum(v[1] for v in categories.values())
            return sum(v[0] for v in categories.values()) * 100 / possible if possible else None
        total = Decimal(0)
        for kind, percent in self.weights.items():
            if not percent:
                continue
            if kind not in categories:
                return None
            earned, possible = categories[kind]
            total += earned / possible * percent
        return total

    def recommendation(self, scores, mean, by_subject=None):
        if not self.promotion:
            return None
        rule = self.promotion
        if mean is None or None in scores or len(scores) < rule.subjects:
            return "Incomplete"
        required = [(by_subject or {}).get(str(key)) for key in rule.compulsory]
        if None in required:
            return "Incomplete"
        if any(score < rule.pass_mark for score in required):
            return "Review"
        passed = sum(score >= rule.pass_mark for score in scores)
        return "Eligible" if mean >= rule.average and passed >= rule.subjects else "Review"

    def grade(self, percentage):
        if percentage is not None:
            return next((g.label for g in reversed(self.grades) if percentage >= g.minimum), None)


class Configuration(Fields):
    school_id: UUID
    revision: int = Field(strict=True, ge=0)
    rules: Rules


class ScheduledRules(Fields):
    effective_on: date
    zone: str
    rules: Rules


class PolicyView(Configuration):
    pending: ScheduledRules | None = None


def local_day(zone):
    try:
        return datetime.now(timezone.utc).astimezone(ZoneInfo(zone)).date()
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Set a valid school time zone before scheduling changes.")


def configuration(school):
    stored = (school.settings_json or {}).get(KEY)
    if stored is not None:
        view = PolicyView(school_id=school.id, **stored)
        # Resolve on every policy read, without a cron job or a write on GET.
        if view.pending and local_day(view.pending.zone) >= view.pending.effective_on:
            return PolicyView(school_id=school.id, revision=view.revision + 1, rules=view.pending.rules)
        return view
    week = list(range(1, 8))
    return PolicyView(school_id=school.id, revision=0, rules=Rules(
        attendance_days=week, exam_days=week, leave_limit=None, grades=[],
        report_title="Term report", report_note=""))


def rules_for(db, sid):
    return configuration(db.get(School, sid)).rules


def check_attendance(db, sid, day):
    rules = rules_for(db, sid)
    rules.check_day(day, attendance=True)
    if day.isoweekday() not in rules.attendance_days:
        raise HTTPException(422, "Attendance is disabled for this weekday in School Configurations.")
