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


def test_study_network(workspace,monkeypatch):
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
    features = net.social.Features(**{k:True for k in net.social.switches})
    with pytest.raises(HTTPException):
        send(owner,"post",public,channel="story",body="Disabled")
    configure(host,features=features)
    from fastapi import BackgroundTasks
    from routes.social import connections as conn
    import json

    def contacts(who,group=private,peer=None):
        with session(who) as s:
            return conn.contacts(who.school_id,group,Response(),peer,s,who)

    def act(who,peer,action,**kw):
        with session(who) as s:
            return conn.contact(conn.Contact(school_id=who.school_id,gid=private,peer=peer,
                action=action,**kw),BackgroundTasks(),s,who)

    with pytest.raises(HTTPException):
        contacts(guest,public)
    local_id=contacts(owner)["members"][0]["id"]
    owner_id=contacts(local)["members"][0]["id"]
    act(owner,local_id,"follow")
    act(local,owner_id,"follow")
    act(local,owner_id,"consent")
    with pytest.raises(HTTPException):
        act(local,owner_id,"message",body="Not yet")
    act(owner,local_id,"consent")
    act(owner,local_id,"message",body="Revise together?")
    msg=contacts(local,peer=owner_id)["messages"][0]
    assert msg["body"]=="Revise together?" and not msg["mine"]
    with session(host) as s:
        assert not conn.safety(host.school_id,Response(),s,host)
    act(local,owner_id,"report",item=msg["id"])
    with session(host) as s:
        assert len(conn.safety(host.school_id,Response(),s,host))==1
    with session(other) as s:
        assert not conn.safety(other.school_id,Response(),s,other)
    with pytest.raises(HTTPException):
        act(owner,local_id,"voice")
    monkeypatch.setenv("TUTOR_COMMUNITY_SERVICES",json.dumps({str(host.school_id):{
        "turn":{"urls":"turns:relay.example.test","secret":"example"}}}))
    act(owner,local_id,"voice")
    call=contacts(local)["calls"][0]["id"]
    with pytest.raises(HTTPException):
        act(owner,local_id,"accept",item=call)
    act(local,owner_id,"accept",item=call)
    with pytest.raises(HTTPException):
        act(owner,local_id,"offer",item=call,sdp="v=0")
    relay=contacts(local,peer=owner_id)["relay"]
    assert relay["credential"]!="example" and "secret" not in relay
    sdp="v=0\r\nm=audio 9 RTP/SAVPF 111\r\na=candidate:1 1 UDP 1 192.0.2.1 9000 typ relay"
    act(owner,local_id,"offer",item=call,sdp=sdp)
    act(local,owner_id,"answer",item=call,sdp=sdp)
    assert contacts(owner)["calls"][0]["answer"].strip()==sdp
    act(local,owner_id,"revoke")
    assert not contacts(owner)["calls"]
    act(local,owner_id,"consent")
    act(owner,local_id,"block")
    with pytest.raises(HTTPException):
        act(local,owner_id,"message",body="Blocked")
    assert not contacts(local,peer=owner_id)["messages"]
    assert not read(guest)["groups"][0]["features"]["chat"]
    with pytest.raises(HTTPException):
        send(guest,"post",public,channel="chat",body="Blocked")
    configure(other,features=features)
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    from fastapi import UploadFile
    from routes.social import attachments as files
    doc=BytesIO()
    canvas=Canvas(doc)
    canvas.drawString(20,20,"Test notes")
    canvas.save()
    doc.seek(0)
    with session(owner) as s:
        upload=files.upload(owner.school_id,public,"pdf","Notes",UploadFile(doc),s,owner)
    with session(guest) as s:
        assert files.download(upload["id"],guest.school_id,public,s,guest).body.startswith(b"%PDF")
    configure(other,features=features.model_copy(update={"pdf":False}))
    assert not read(guest)["posts"]
    with session(guest) as s,pytest.raises(HTTPException):
        files.download(upload["id"],guest.school_id,public,s,guest)
    configure(other,features=features)
    send(owner,"remove",public,upload["id"])
    with session(guest) as s,pytest.raises(HTTPException):
        files.download(upload["id"],guest.school_id,public,s,guest)
    for kind in ("profile","story","chat","live"):
        send(owner,"post",public,channel=kind,body="Learn together")
        item = read(guest,view=kind)["posts"][0]
        assert item["channel"] == kind
        assert not read(guest)["posts"]
        with pytest.raises(HTTPException):
            send(guest,"share",public,item["id"])
    with session(host) as s:
        net.scope(s, host, host.school_id)
        s.execute(text("UPDATE study_entries SET expires=clock_timestamp() WHERE channel='story' AND gid=:gid"),dict(gid=public))
        s.commit()
    assert not read(guest,view="story")["posts"]
    assert read(host,view="story")["posts"]
    room = item["id"]
    send(guest,"comment",public,room,body="Question")
    assert read(owner,view="live")["posts"][0]["comments"][0]["body"]=="Question"
    with pytest.raises(HTTPException):
        send(guest,"end",public,room)
    draw=conn.Stroke(school_id=guest.school_id,gid=public,room=room,points=[(0,1),(50,90)],pen="red")
    with session(guest) as s:
        conn.draw(draw,s,guest)
    assert read(owner,view="live")["posts"][0]["comments"][-1]["details"]["pen"]=="red"
    send(owner,"end",public,room)
    with session(guest) as s,pytest.raises(HTTPException):
        conn.draw(draw,s,guest)
    assert not read(guest,view="live")["posts"]
    with pytest.raises(HTTPException):
        send(guest,"comment",public,room,body="Late")
    with pytest.raises(HTTPException):
        send(owner,"post",public,channel="rich",body="Bad upload",details=dict(image="QUJD"))
    send(owner,"post",public,channel="rich",body="Revision",details=dict(heading="Photosynthesis",
         code="x = 1",options=["Day","Night"]))
    rich = read(guest,view="discover",search="photosyn")["posts"][0]["id"]
    assert read(guest,view="recommended")["posts"][0]["id"]==rich
    assert not read(guest,view="discover",search="chemistry")["posts"]
    send(guest,"react",public,rich,choice="Helpful")
    send(guest,"react",public,rich,choice="Curious")
    send(guest,"vote",public,rich,choice="Day")
    with pytest.raises(HTTPException):
        send(guest,"vote",public,rich,choice="Impossible")
    row = read(guest)["posts"][0]
    assert row["votes"] == {"Day":1} and row["reactions"] == {"Curious":1}
    assert read(guest)["groups"][0]["unread"] > 0
    send(guest,"seen",public)
    assert not read(guest)["groups"][0]["unread"]
    configure(other)
    assert not read(guest)["posts"] and not read(guest,view="chat")["posts"]
    with pytest.raises(HTTPException):
        send(guest,"comment",public,rich,body="Restricted")
    configure(host)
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


def test_image_sanitisation():
    import base64
    from io import BytesIO
    from PIL import Image, PngImagePlugin

    source = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("location","private location")
    Image.new("RGB",(1500,500),"teal").save(source,format="PNG",pnginfo=info)
    result = net.social.clean_image(base64.b64encode(source.getvalue()))
    payload = base64.b64decode(result)
    assert b"private location" not in payload
    with Image.open(BytesIO(payload)) as image:
        assert image.format == "JPEG" and image.size == (900,300)


def test_independent_group_policy():
    local = net.social.Features(story=True, story_hours=6, live=True, live_minutes=20,
                                reactions=True, labels=["Helpful","Curious"])
    host = net.social.Features(story=True, story_hours=2, live=True, live_minutes=60,
                               reactions=True, labels=["Helpful","Inspiring"])
    flags = net.social.effective(local,host.model_dump())
    assert flags["story_hours"] == 2 and flags["live_minutes"] == 20
    assert flags["labels"] == ["Helpful"]
    assert not flags["chat"] and not flags["profile"]


def test_attachment_rendering():
    from routes.social.attachments import render
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    from pypdf import PdfReader
    source=BytesIO()
    page=Canvas(source)
    page.drawString(50,50,"Biology")
    page.linkURL("https://example.org",(40,40,120,80))
    page.showPage()
    page.save()
    result=PdfReader(BytesIO(render("pdf",source.getvalue())))
    assert len(result.pages)==1 and not result.pages[0].get("/Annots")
    with pytest.raises(HTTPException):
        render("pdf", b"invalid")


def test_video_transcoding():
    import shutil
    import subprocess
    from routes.social.attachments import render
    if not shutil.which("ffmpeg"):
        pytest.skip("requires FFmpeg in the API image")
    sample=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=teal:s=80x80:d=0.4",
        "-c:v","libvpx","-threads","1","-f","webm","pipe:1"])
    assert render("video",sample)[4:8]==b"ftyp"
    with pytest.raises(HTTPException):
        render("video",b"not a movie")


def test_push_privacy(monkeypatch):
    from routes.social.connections import deliver
    sent=[]
    monkeypatch.setattr("pywebpush.webpush",lambda **kw:sent.append(kw))
    provider=dict(hosts=["push.example.test"],private="key",subject="mailto:test@example.org")
    deliver(dict(endpoint="https://other.example.test/id"),provider)
    assert not sent
    deliver(dict(endpoint="https://push.example.test/id"),provider)
    assert sent[0]["data"]=="update"
