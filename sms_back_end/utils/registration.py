from uuid import UUID
from sqlalchemy import text


def selected(db, enrollment):
    """An absent registration or explicit release retains ordinary class access."""
    row = db.execute(text("""SELECT snapshot FROM subject_registrations
        WHERE school_id=:school AND placement=:pid ORDER BY revision DESC LIMIT 1"""),
        dict(school=enrollment.school_id, pid=enrollment.id)).scalar()
    if not row or not row.get("course"):
        return None
    return {UUID(key) for key in row["subjects"]}


def permitted(db, enrollment, column):
    ids = selected(db, enrollment)
    return True if ids is None else column.in_(ids)


def includes(db, enrollment, subject):
    ids = selected(db, enrollment)
    return ids is None or subject in ids


def excluded_placements(db, school, placements, subject):
    """Resolve a mark sheet in one query without changing saved results."""
    if not placements:
        return set()
    rows = db.execute(text("""SELECT DISTINCT ON (placement) placement,course,snapshot
        FROM subject_registrations WHERE school_id=:sid AND placement=ANY(:placements)
        ORDER BY placement,revision DESC"""), dict(sid=school, placements=placements))
    return {r.placement for r in rows if r.course and str(subject) not in r.snapshot["subjects"]}
