"""Optional indicators. Daily attendance contributes only to the overall mean."""
from uuid import UUID
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import text
from database.multi_tenant_school_management.models import StudentAttendance


def rounded(value):
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def attendance_mean(db, sid, student, term, policy, mean):
    rule = policy.gradebook.attendance
    if not rule:
        return mean, None
    values = {"present":100, "absent":0, "late":rule.late, "excused":rule.excused}
    days = db.query(StudentAttendance.status).filter_by(school_id=sid, student_id=student,
        term_id=term).all()
    scores = [values[s] for s, in days if values.get(s) is not None]
    rate = Decimal(sum(scores))/len(scores) if scores else None
    adjusted = None if rate is None or mean is None else rounded(
        (Decimal(str(mean))*(100-rule.weight)+rate*rule.weight)/100)
    return adjusted, dict(weight=rule.weight, days=len(scores), academic=mean,
                          rate=rounded(rate) if rate is not None else None)


def metrics(book, subjects, programme=None):
    points = units = earned = 0
    complete = True
    for row in subjects:
        score = row["percentage"]
        if score is None:
            if not row.get("exempt"):
                complete = False
            continue
        key = row["subject_id"]
        credit = 1
        if book.credits:
            rule = book.credits
            credit = (programme or {}).get(key, rule.subjects.get(UUID(key),rule.default))
            row["credits"] = credit
            row["earned"] = credit if score >= rule.pass_mark else 0
            earned += row["earned"]
        units += credit
        if book.gpa:
            value = next(b.points for b in reversed(book.gpa) if score>=b.minimum)
            points += value*credit
            row["points"] = float(value)
    result = {}
    if book.gpa:
        result["gpa"] = rounded(points/units) if complete and units else None
    if book.credits:
        result["credits"] = dict(attempted=units,earned=earned)
    return result


def enrich(db, sid, placement, term, policy, subjects, mean):
    book = policy.gradebook
    programme = {}
    if book.credits and book.credits.programme:
        snap = db.scalar(text("""SELECT snapshot FROM subject_registrations
            WHERE school_id=:sid AND placement=:id ORDER BY revision DESC LIMIT 1"""),
            dict(sid=sid,id=placement.id))
        if snap and snap.get("course"):
            programme = {u["subject"]:u["credits"] for u in snap["course"]["units"]
                         if u["subject"] in snap["subjects"]}
    totals = metrics(book,subjects,programme)
    mean, attendance = attendance_mean(db,sid,placement.student_id,term,policy,mean)
    if attendance:
        totals["attendance_contribution"] = attendance
    return mean, totals


def lines(card):
    if "gpa" in card:
        yield "Term GPA", str(card["gpa"]) if card["gpa"] is not None else "Incomplete"
    if "credits" in card:
        c=card["credits"]
        yield "Term credits earned", f'{c["earned"]} / {c["attempted"]}'
    if "attendance_contribution" in card:
        a=card["attendance_contribution"]
        value = f'{a["rate"]}%' if a["rate"] is not None else "No eligible days"
        yield f'Attendance ({a["weight"]}% of average)', value
