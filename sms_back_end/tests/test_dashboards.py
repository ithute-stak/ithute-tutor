from datetime import date,timedelta
from uuid import uuid4
import pytest
from fastapi import HTTPException,Response
from pydantic import ValidationError
from sqlalchemy import text

from routes import dashboards as d
from test_school_postgres import workspace,select_school
from test_boarding import setup_stays
from utils.school_context import SchoolContext


def test_dashboard(workspace,monkeypatch):
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    today = date(2027,1,10)
    monkeypatch.setattr(d,"school_today",lambda *_:today)
    _,ids,_,_ = setup_stays(db,ctx,today)
    policy = d.settings(Response(),db,ctx)
    assert d.view(Response(),db,ctx)["trend"] is None
    with pytest.raises(HTTPException,match="School changed"):
        d.configure(policy.model_copy(update={"school_id":a.id}),db,ctx)
    student = SchoolContext(b.id,"student",ids[0])
    with pytest.raises(HTTPException,match="permission"):
        d.admins(student)
    policy.layouts["student"] = d.Layout(message="Your studies",priority=["results"])
    policy.layouts["admin"].message = "Private"
    policy.attendance,policy.days = True,3
    saved = d.configure(policy,db,ctx)
    with pytest.raises(HTTPException,match="settings changed"):
        d.configure(policy,db,ctx)
    assert d.latest(db,a.id).revision==0
    for n,status in enumerate(["present","late","absent","excused"]):
        db.execute(text("""INSERT INTO student_attendance(id,school_id,student_id,attendance_date,status)
            VALUES(:id,:sid,:uid,:day,:status)"""),dict(id=uuid4(),sid=b.id,uid=ids[0],day=today-timedelta(days=n),status=status))
    trend = d.view(Response(),db,ctx)["trend"]
    assert len(trend)==3 and trend[-1]["present"]==1 and trend[0]["absent"]==1
    for role,key in [("guardian","family"),("class_teacher","teacher"),("prefect","student"),("bursar","staff")]:
        view = d.view(Response(),db,SchoolContext(b.id,role,user.id))
        assert view["audience"]==key and view["trend"] is None and view["layout"].message!="Private"
    cmd = d.Pins(school_id=b.id,revision=saved.revision,version=0,audience="student",pins=["assignments"])
    with pytest.raises(HTTPException,match="unavailable"):
        d.pin(cmd.model_copy(update={"pins":["access"]}),db,student)
    d.pin(cmd,db,student)
    with pytest.raises(HTTPException,match="pins changed"):
        d.pin(cmd,db,student)
    assert d.view(Response(),db,student)["pins"]==["assignments"]
    assert not d.view(Response(),db,SchoolContext(b.id,"student",ids[1]))["pins"]
    saved.layouts["student"].pins_enabled=False
    d.configure(saved,db,ctx)
    assert not d.view(Response(),db,student)["pins"]
    with pytest.raises(HTTPException,match="unavailable"):
        d.pin(cmd.model_copy(update={"revision":2,"version":1}),db,student)
    saved.layouts["student"].priority=["https://example.org"]
    with pytest.raises(ValidationError):
        d.Settings.model_validate(saved.model_dump())
