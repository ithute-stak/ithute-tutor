"""Guardian actions are scoped to the precise PDF publication served."""
from sqlalchemy import text


def mark(db, ctx, student, term, stamp, action):
    column = {"confirm":"confirmed_at","open":"opened_at","download":"downloaded_at"}[action]
    db.execute(text(f"""INSERT INTO tutor_report_activity AS a
        (school_id,student_id,term_id,guardian_id,published_at,{column})
        VALUES (:sid,:student,:term,:guardian,:stamp,clock_timestamp())
        ON CONFLICT (school_id,student_id,term_id,guardian_id,published_at)
        DO UPDATE SET {column}=coalesce(a.{column},excluded.{column}),
        state=CASE WHEN a.state='queued' THEN 'cancelled' ELSE a.state END"""),
        dict(sid=ctx.school_id,student=student,term=term,guardian=ctx.user_id,stamp=stamp))
    db.commit()
