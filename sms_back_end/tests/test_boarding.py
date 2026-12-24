from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import text

from database.multi_tenant_school_management.models import (
    User, SchoolMembership, Person, Student, StudentEnrollment, FeeInvoice,
)
from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm
from routes import boarding as board
from test_school_postgres import workspace, select_school
from utils.school_context import SchoolContext


def setup_stays(db, ctx, today):
    sid = ctx.school_id
    dates = dict(start_date=today,end_date=today+timedelta(days=29))
    year = AcademicYear(school_id=sid,name="Year",**dates)
    db.add(year)
    db.flush()
    term = AcademicTerm(school_id=sid,academic_year_id=year.id,name="First",**dates)
    db.add(term)
    ids = [uuid4(),uuid4()]
    for uid in ids:
        db.add(User(id=uid,school_id=sid,username=str(uid),email=f"{uid}@example.org",role="student"))
        db.flush()
        db.add(SchoolMembership(school_id=sid,user_id=uid,role="student"))
        db.flush()
        db.add(Person(id=uid,first_name="Boarding",last_name="Learner",gender="female",
                      date_of_birth=date(2013,1,1),nationality="Mosotho"))
        db.add(Student(id=uid,admission_number=uuid4().hex[:10]))
        db.flush()
        db.add(StudentEnrollment(school_id=sid,student_id=uid,start_date=today,academic_year_id=year.id))
    db.commit()
    saved = board.configure(board.Policy(school_id=sid,enabled=True,proration="per_night",rent="1000.00"),db,ctx)
    room = board.save_room(board.Room(school_id=sid,hostel="West",room="Suite",beds=["A","B","C"],holds=["C"]),db,ctx)
    data = board.dashboard(Response(),db,ctx)
    assert data["summary"]["available"]==2
    cmd = board.Reservation(school_id=sid,room=room.id,room_revision=room.revision,bed="A",
        policy_revision=saved.revision,student=ids[0],term=term.id,arrival=today,
        departure=today+timedelta(days=7),currency=data["currency"])
    return cmd,ids,room,saved


def test_boarding_lifecycle(workspace,monkeypatch):
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    today = date(2027,1,1)
    monkeypatch.setattr(board,"school_today",lambda *_:today)
    assert not board.dashboard(Response(),db,ctx)["policy"].enabled
    with pytest.raises(HTTPException,match="School changed"):
        board.configure(board.Policy(school_id=a.id,enabled=True),db,ctx)
    cmd,ids,room,policy = setup_stays(db,ctx,today)
    assert not board.policy(db,a.id).enabled and not board.inventory(db,a.id)
    with pytest.raises(HTTPException,match="disabled"):
        board.dashboard(Response(),db,SchoolContext(b.id,"hostel_master",user.id))
    with pytest.raises(HTTPException,match="unavailable"):
        board.reserve(cmd.model_copy(update=dict(bed="C")),db,ctx)
    with pytest.raises(HTTPException,match="night"):
        board.reserve(cmd.model_copy(update=dict(departure=today)),db,ctx)
    first = board.reserve(cmd,db,ctx)
    assert first["estimate"]=="233.33"
    for changes in [dict(student=ids[1]),dict(bed="B")]:
        with pytest.raises(HTTPException,match="already"):
            board.reserve(cmd.model_copy(update=changes),db,ctx)
    with pytest.raises(HTTPException,match="held"):
        board.save_room(room.model_copy(update=dict(holds=["A"])),db,ctx)
    with pytest.raises(HTTPException,match="open stays"):
        board.configure(policy.model_copy(update=dict(enabled=False)),db,ctx)
    def change(action):
        return board.change(first["id"],board.Action(school_id=b.id,action=action),db,ctx)
    with pytest.raises(HTTPException,match="before checking out"):
        change("check_out")
    change("check_in")
    with pytest.raises(HTTPException,match="cancelled"):
        change("cancel")
    assert board.dashboard(Response(),db,ctx)["summary"]["occupied"]==1
    updated = board.configure(policy.model_copy(update=dict(proration="full_term",rent=900)),db,ctx)
    today += timedelta(days=3)
    change("check_out")
    view = board.dashboard(Response(),db,ctx)
    assert view["stays"][0]["estimate"]=="100.00" and view["summary"]["available"]==2
    cmd.arrival,cmd.policy_revision=today,updated.revision
    second = board.reserve(cmd,db,ctx)
    assert second["estimate"]=="900.00"
    board.change(second["id"],board.Action(school_id=b.id,action="cancel"),db,ctx)
    assert db.scalar(text("SELECT count(*) FROM boarding_nights WHERE school_id=:sid"),dict(sid=b.id))==3
    assert not db.query(FeeInvoice).filter_by(school_id=b.id).count()
