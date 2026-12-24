from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import text

from routes import rollout as r, rollout_import as imp, readiness, records
from test_school_postgres import workspace, select_school
from test_boarding import setup_stays


def test_evidence_and_expiration(workspace,monkeypatch):
    db,user,(a,b),links = workspace
    ctx = select_school(db,user,b)
    today = date(2027,2,1)
    monkeypatch.setattr(readiness,"school_today",lambda *_:today)
    controls = r.Controls(roles=["school_admin"],training="Pilot",recovery_days=7,restore_minutes=30,target=today)
    r.configure(r.Plan(school_id=b.id,revision=0,checks=[],modules=["admissions","attendance"],controls=controls),db,ctx)
    def state():
        return r.snapshot(db,b.id)
    assert r.lesson(Response(),db,ctx)["topic"] == "Pilot"
    assert not r.lesson(Response(),db,r.SchoolContext(b.id,"teacher",user.id))
    review = r.Review(school_id=b.id,revision=1,decision="approve",confirmed=[],evidence="Pilot",reports=state()["reports"])
    with pytest.raises(HTTPException,match="readiness"):
        r.review(review,db,ctx)
    cmd = r.Evidence(school_id=b.id,revision=1,kind="training",reference="QA",passed=True,member=links[0].id)
    with pytest.raises(HTTPException,match="current member"):
        r.evidence(cmd,db,ctx)
    cmd.member = links[1].id
    r.evidence(cmd,db,ctx)
    assert not r.lesson(Response(),db,ctx)
    cmd.kind,cmd.member,cmd.minutes = "recovery",None,31
    r.evidence(cmd,db,ctx)
    assert "exceeded" in state()["readiness"]["blockers"][0]
    cmd.minutes = 20
    r.evidence(cmd,db,ctx)
    assert not state()["readiness"]["blockers"]
    with pytest.raises(HTTPException,match="Evidence changed"):
        r.review(review,db,ctx)
    review.sequence=state()["readiness"]["sequence"]
    r.review(review,db,ctx)
    assert state()["state"]=="approve"
    today += timedelta(days=7)
    assert state()["state"]=="changed" and "expired" in state()["readiness"]["blockers"][0]


def test_fill_only_migration(workspace):
    db,user,(a,b),links = workspace
    ctx = select_school(db,user,b)
    _,ids,_,_ = setup_stays(db,ctx,date(2027,1,1))
    field = uuid4()
    records.configure(records.Settings(revision=0,school_id=b.id,fields=[
        records.Definition(kind="student",id=field,label="House",format="text")]),db,ctx)
    numbers = [db.get(records.Student,i).admission_number for i in ids]
    csv = f"admission_number,value\n{numbers[0]},West\n{numbers[1]},East"
    cmd = imp.Batch(school_id=b.id,revision=0,field=field,csv_text=csv)
    def run(**changes):
        return imp.migrate(cmd.model_copy(update=changes),db,ctx)
    with pytest.raises(HTTPException,match="not enabled"):
        run()
    r.configure(r.Plan(school_id=b.id,revision=0,checks=[],modules=["records"],
        controls=r.Controls(import_fields=[field],batch_limit=2)),db,ctx)
    cmd.revision=1
    for invalid in [csv.replace(numbers[1],numbers[0]),csv.replace(numbers[1],"unknown"),csv+"\nother,North"]:
        with pytest.raises(HTTPException):
            run(csv_text=invalid)
    with pytest.raises(HTTPException,match="School changed"):
        run(school_id=a.id)
    preview = run()["preview"]
    def profile():
        return records.load(db,b.id,"student",ids[0])
    assert not profile()["values"]
    with pytest.raises(HTTPException,match="changed"):
        run(preview=preview,csv_text=csv.replace("West","North"))
    result = run(preview=preview)
    assert profile()["values"][str(field)]=="West"
    with pytest.raises(HTTPException,match="already"):
        run(preview=preview)
    imp.undo(result["batch"],imp.Request(school_id=b.id,revision=1),db,ctx)
    assert not profile()["values"]
    result = run(preview=run()["preview"])
    db.execute(text("UPDATE school_records SET revision=revision+1 WHERE school_id=:s AND target=:t"),
        dict(s=b.id,t=ids[1]))
    with pytest.raises(HTTPException,match="profile changed"):
        imp.undo(result["batch"],imp.Request(school_id=b.id,revision=1),db,ctx)
    assert profile()["values"][str(field)]=="West"
