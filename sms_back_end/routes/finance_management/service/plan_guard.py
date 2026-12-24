"""Shared guards for the original invoice and receipt entry points."""
from sqlalchemy import text


def managed(db, sid, student, start, end):
    return db.scalar(text("""SELECT EXISTS (
        SELECT 1 FROM student_enrollments e JOIN academic_years y
          ON y.school_id=e.school_id AND y.id=e.academic_year_id
        JOIN LATERAL (SELECT data FROM fee_actions WHERE school_id=e.school_id
            AND placement=e.id AND kind='plan' ORDER BY seq DESC LIMIT 1) latest ON true
        WHERE e.school_id=:sid AND e.student_id=:student AND y.start_date<=:end AND y.end_date>=:start
        AND latest.data->>'state' <> 'released')"""),
        dict(sid=sid, student=student, start=start, end=end))


def policy(db, sid):
    row = db.execute(text("""SELECT id,data FROM fee_actions WHERE school_id=:sid
        AND kind='policy' ORDER BY seq DESC LIMIT 1"""), dict(sid=sid)).first()
    if row:
        return dict(row.data, version=str(row.id))
    return dict(enabled=False, strict=False, scheduled=False, credit="manual", version=None)
