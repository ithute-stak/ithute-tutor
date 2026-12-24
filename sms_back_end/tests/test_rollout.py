from datetime import date
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from pydantic import ValidationError
from routes import rollout as r
from test_school_postgres import workspace, select_school
from test_boarding import setup_stays
from utils.school_context import SchoolContext
from database.multi_tenant_school_management.models import FeeInvoice


def test_school_review(workspace):
    db, user, (a,b), _ = workspace
    ctx = select_school(db,user,b)
    assert r.snapshot(db,b.id)["modules"] == []
    plan = r.Plan(school_id=b.id, revision=0, modules=list(r.REPORTS), checks=["Test recovery"])
    with pytest.raises(HTTPException, match="School changed"):
        r.configure(plan.model_copy(update=dict(school_id=a.id)),db,ctx)
    with pytest.raises(ValidationError):
        r.Plan(**{**plan.model_dump(),"checks":["Test"," test "]})
    with pytest.raises(HTTPException, match="permission"):
        r.admin(SchoolContext(b.id,"teacher",user.id))
    r.configure(plan,db,ctx)
    with pytest.raises(HTTPException, match="Review changed"):
        r.configure(plan,db,ctx)
    state = r.snapshot(db,b.id)
    cmd = r.Review(school_id=b.id, revision=1, decision="approve", evidence="QA report",
        confirmed=[], reports=state["reports"])
    with pytest.raises(HTTPException, match="checklist"):
        r.review(cmd,db,ctx)
    cmd.confirmed = plan.checks
    r.review(cmd,db,ctx)
    assert r.snapshot(db,b.id)["state"] == "approve"
    _, ids, _, _ = setup_stays(db,ctx,date(2027,1,1))
    state = r.snapshot(db,b.id)
    assert state["state"] == "changed" and state["reports"]["enrolment"]["learners"] == 2
    cmd.revision = 2
    with pytest.raises(HTTPException, match="current report"):
        r.review(cmd,db,ctx)
    db.add(FeeInvoice(school_id=b.id, student_id=ids[0], invoice_number="TEST-ROLLOUT",
        assignment_id=db.scalar(text("""INSERT INTO fee_actions(school_id,id,actor,kind,data)
            VALUES (:sid,gen_random_uuid(),:actor,'boarding','{}') RETURNING id"""),dict(sid=b.id,actor=user.id)),
        amount_due=100, amount_paid=30, balance=70, status="partial", due_date=date(2027,1,10)))
    db.flush()
    cmd.reports = r.snapshot(db,b.id)["reports"]
    assert cmd.reports["finance"]["exceptions"] == 1
    with pytest.raises(HTTPException, match="exceptions"):
        r.review(cmd,db,ctx)
    cmd.decision, cmd.confirmed = "defer", []
    r.review(cmd,db,ctx)
    assert r.snapshot(db,b.id)["state"] == "defer"
    from database.session import SessionLocal
    with SessionLocal(bind=db.get_bind(), join_transaction_mode="create_savepoint") as second:
        select_school(second,user,a)
        assert not r.snapshot(second,a.id)["history"] and not r.snapshot(second,b.id)["history"]
