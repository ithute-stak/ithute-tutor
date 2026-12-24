from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text

from database.session import SessionLocal, bind_actor, bind_school
from database.multi_tenant_school_management.models import (
    User, SchoolMembership, Person, Student, StudentEnrollment,
)
from database.multi_tenant_school_management.models.academic_core import AcademicYear
from routes.social import community as net
from test_school_postgres import workspace
from utils.school_context import SchoolContext


def test_study_network(workspace):
    db, user, (a, b), _ = workspace

    def session(ctx):
        s = SessionLocal(bind=db.connection(), join_transaction_mode="create_savepoint")
        bind_actor(s, ctx.user_id)
        bind_school(s, ctx.school_id)
        return s

    def configure(ctx, **changes):
        policy = net.Settings(school_id=ctx.school_id, enabled=True, exchange=True)
        with session(ctx) as s:
            return net.configure(policy.model_copy(update=changes), s, ctx)

    def learner(admin):
        sid, uid = admin.school_id, uuid4()
        with session(admin) as s:
            year = AcademicYear(school_id=sid,name=str(uid)[:8],start_date=date(2027,1,1),end_date=date(2027,12,31))
            s.add(year)
            s.add(User(id=uid,school_id=sid,username=str(uid),email=f"{uid}@example.org",role="student"))
            s.flush()
            s.add(SchoolMembership(school_id=sid,user_id=uid,role="student"))
            s.flush()
            s.add(Person(id=uid,first_name="Confidential",last_name="Learner",gender="female",
                         date_of_birth=date(2013,1,1),nationality="Mosotho"))
            s.add(Student(id=uid,admission_number=uuid4().hex[:10]))
            s.flush()
            s.add(StudentEnrollment(school_id=sid,student_id=uid,start_date=year.start_date,academic_year_id=year.id))
            s.commit()
        return SchoolContext(sid,"student",uid)

    def send(ctx, action, gid=None, target=None, **values):
        with session(ctx) as s:
            return net.change(net.Command(school_id=ctx.school_id,action=action,gid=gid,target=target,**values),s,ctx)["gid"]

    def read(ctx, **options):
        with session(ctx) as s:
            return net.timeline(ctx.school_id,Response(),offset=0,db=s,ctx=ctx,**options)

    host, other = [SchoolContext(x.id,"school_admin",user.id) for x in (a,b)]
    owner, local, guest = learner(host), learner(host), learner(other)
    assert not read(owner)["policy"].enabled
    with pytest.raises(HTTPException):
        send(owner,"create",title="Blocked",topic="English")
    configure(host)
    configure(other,exchange=False)
    public = send(owner,"create",title="Science lab",topic="Science",public=True)
    private = send(owner,"create",title="Study club",topic="Maths")
    send(owner,"post",public,body="How do plants grow?")
    assert not read(guest)["groups"]
    configure(other)
    assert [x["id"] for x in read(guest)["groups"]] == [public]
    assert not read(guest)["posts"]
    with pytest.raises(HTTPException):
        send(guest,"join",private)
    send(local,"join",private)
    with pytest.raises(HTTPException):
        send(local,"post",private,body="Pending")
    req = read(owner)["requests"][0]
    send(owner,"approve",private,req.id)
    send(local,"post",private,body="Private notes")
    send(guest,"join",public)
    feed = read(guest)
    assert len(feed["posts"]) == 1
    assert str(owner.user_id) not in str(jsonable_encoder(feed))
    post = feed["posts"][0]["id"]
    send(guest,"comment",public,post,body="Photosynthesis")
    send(guest,"like",public,post)
    send(guest,"save",public,post)
    send(guest,"share",public,post)
    send(guest,"report",public,post)
    assert read(host,gid=public)["posts"][-1]["reported"]
    assert read(host,reports=True)["posts"][0]["id"] == post
    send(host,"dismiss",public,post)
    assert not read(host,reports=True)["posts"]
    assert not read(other)["posts"]
    configure(other,sharing=False,creation=False)
    with pytest.raises(HTTPException):
        send(guest,"share",public,post)
    with pytest.raises(HTTPException):
        send(guest,"create",title="Disabled",topic="Science")
    configure(other)
    send(guest,"like",public,post)
    send(guest,"save",public,post)
    assert not read(guest,saved=True)["posts"]
    assert not read(guest)["posts"][-1]["likes"]
    send(guest,"save",public,post)
    send(guest,"like",public,post)
    saved = read(guest,saved=True)["posts"][0]
    assert saved["likes"] == saved["shares"] == 1 and saved["comments"][0]["body"] == "Photosynthesis"
    with pytest.raises(HTTPException):
        send(owner,"share",private,post)
    with pytest.raises(HTTPException):
        send(guest,"remove",public,post)
    configure(host,exchange=False)
    assert not read(guest)["posts"]
    configure(host)
    send(host,"remove",public,post)
    assert not read(guest)["posts"]
    send(guest,"leave",public)
    send(guest,"join",public)
    send(owner,"block",private,req.id)
    assert not read(local)["posts"]
    with pytest.raises(HTTPException):
        send(local,"join",private)
    with session(guest) as s:
        assert not s.scalar(text("SELECT count(*) FROM study_entries"))
        net.scope(s,guest,guest.school_id)
        assert not s.scalar(text("SELECT count(*) FROM study_entries WHERE gid=:g"),dict(g=private))
    with pytest.raises(HTTPException):
        read(SchoolContext(a.id,"student",uuid4()))
