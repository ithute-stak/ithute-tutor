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


def test_school_personalisation_and_inbox(workspace,monkeypatch):
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    today = date(2027,1,10)
    monkeypatch.setattr(d,"school_today",lambda *_:today)
    _,ids,_,_ = setup_stays(db,ctx,today)
    other = SchoolContext(b.id,"student",ids[0])
    policy = d.latest(db,b.id)
    policy.analysis,policy.days,policy.theme = True,2,"dark"
    from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication
    db.add(AdmissionApplication(school_id=b.id,applicant_first_name="Test",applicant_last_name="Only",
             guardian_name="Sample",status="waitlisted"))
    policy.admissions = True
    policy.layouts["admin"].widgets = ["analysis","admissions","inbox"]
    saved = d.configure(policy,db,ctx)
    for n,status in enumerate(["present","late","absent","excused","late"]):
        db.execute(text("""INSERT INTO student_attendance(id,school_id,student_id,attendance_date,status)
            VALUES(:id,:sid,:uid,:day,:status)"""),dict(id=uuid4(),sid=b.id,uid=ids[0],day=today-timedelta(days=n),status=status))
    report = d.view(Response(),db,ctx)
    assert report["widgets"]==["analysis","admissions","inbox"]
    assert report["admissions"]=={"waitlisted":1}
    assert d.view(Response(),db,other)["admissions"] is None
    assert d.view(Response(),db,ctx,summary=False)["admissions"] is None
    assert report["analysis"]["previous"]["absent"]==1 and report["analysis"]["previous"]["late"]==0
    assert report["analysis"]["current"]["marks"]==2
    assert d.view(Response(),db,other)["analysis"] is None
    cmd = d.Appearance(school_id=b.id,revision=1,theme="light")
    d.appearance(cmd,db,other)
    assert d.view(Response(),db,other)["override"]=="light"
    assert d.view(Response(),db,ctx)["override"] is None
    mine = d.Notification(school_id=b.id,user_id=user.id,title="Task 5%",message="Review",event="test")
    theirs = d.Notification(school_id=b.id,user_id=ids[0],title="Private",message="Hello",event="test")
    db.add_all([mine,theirs])
    db.commit()
    def get(**kw):
        return d.messages(Response(),db=db,ctx=ctx,**kw)
    assert get(search="%")["items"][0]["id"]==mine.id
    assert get(search="Private")["items"]==[]
    update = d.Read(school_id=b.id,ids=[mine.id],read=True)
    with pytest.raises(HTTPException,match="unavailable"):
        d.change_read(update.model_copy(update={"ids":[mine.id,theirs.id]}),db,ctx)
    with pytest.raises(HTTPException,match="School changed"):
        d.change_read(update.model_copy(update={"school_id":a.id}),db,ctx)
    assert get()["unread"]==1
    d.change_read(update,db,ctx)
    assert not get(unread=True)["items"]
    d.change_read(update.model_copy(update={"read":False}),db,ctx)
    assert get()["unread"]==1
    saved.personal_theme=False
    saved.layouts["student"].notifications=False
    d.configure(saved,db,ctx)
    with pytest.raises(HTTPException,match="disabled"):
        d.messages(Response(),db=db,ctx=other)
    with pytest.raises(HTTPException,match="manages"):
        d.appearance(cmd.model_copy(update={"revision":2}),db,other)
    assert d.view(Response(),db,other)["override"] is None
    saved.layouts["student"].widgets=["analysis"]
    with pytest.raises(ValidationError):
        d.Settings.model_validate(saved.model_dump())
