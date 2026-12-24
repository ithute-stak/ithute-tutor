"""Authorised, on-demand access avoids embedding videos or documents in feeds."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from utils.school_context import SchoolContext
from .community import access, check
from .connections import group_access

router=APIRouter(prefix="/community",tags=["Community media"])
types={"pdf":"application/pdf","video":"video/mp4"}


def render(kind,raw):
    with TemporaryDirectory() as work:
        source=Path(work,"input")
        source.write_bytes(raw)
        try:
            subprocess.run([sys.executable,"-I",str(Path(__file__).with_name("render_attachment.py").resolve()),kind],
                           cwd=work,timeout=45,check=True,env={"PATH":"/usr/local/bin:/usr/bin:/bin","OPENBLAS_NUM_THREADS":"1"},
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            return Path(work,"output").read_bytes()
        except (OSError,subprocess.SubprocessError):
            raise HTTPException(422,"Unable to process this file. Use a smaller MP4, WebM or PDF of up to 30 pages.")


@router.post("/files")
def upload(school:UUID=Form(...),gid:UUID=Form(...),kind:Literal["pdf","video"]=Form(...),
           caption:str=Form(...,min_length=1,max_length=3000),file:UploadFile=File(...),
           db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    args,_,flags=group_access(db,ctx,school,gid)
    switch="videos" if kind=="video" else "pdf"
    check(flags["rich"] and flags[switch])
    check(caption.strip(),"Enter a caption",422)
    limit=flags["file_mb"]*1024**2
    raw=file.file.read(limit+1)
    check(0<len(raw)<=limit,"Attachment exceeds the school limit",413)
    db.rollback()
    clean=render(kind,raw)
    args,_,flags=group_access(db,ctx,school,gid,True)
    check(flags["rich"] and flags[switch] and len(raw)<=flags["file_mb"]*1024**2)
    args.update(id=uuid4(),caption=caption.strip(),details=json.dumps(dict(attachment=kind)),kind=kind)
    db.execute(text("""INSERT INTO study_entries(gid,id,author,body,channel,details)
        VALUES(:gid,:id,:me,:caption,'rich',CAST(:details AS jsonb))"""),args)
    db.execute(text("INSERT INTO study_files VALUES(:gid,:id,:kind,:payload)"),dict(args,payload=clean))
    db.commit()
    return dict(id=args["id"])


@router.get("/files/{entry}")
def download(entry:UUID,school:UUID,gid:UUID,db:Session=Depends(get_db),ctx:SchoolContext=Depends(access)):
    args,_,flags=group_access(db,ctx,school,gid,moderate=True)
    row=db.execute(text("SELECT kind,payload FROM study_files WHERE entry=:entry AND gid=:gid"),dict(args,entry=entry)).first()
    check(row and (args["manage"] or (flags["rich"] and flags["videos" if row.kind=="video" else "pdf"])),
          "Attachment unavailable",404)
    return Response(bytes(row.payload),media_type=types[row.kind],
                    headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})
