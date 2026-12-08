from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from fastapi import HTTPException
import json
from uuid import uuid4

class CourseEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    label: str = Field(min_length=2,max_length=120)
    topics: list[str] = Field(min_length=1,max_length=20)
    content: str = Field(default='',max_length=20000)
    active: bool = True

    @field_validator("topics")
    @classmethod
    def validate_topics(cls, values):
        values = [v.strip() for v in values]
        if any(not v or len(v)>500 for v in values):
            raise ValueError("Each topic must contain 1–500 characters")
        return values

def catalog(db, active_only=False):
    rows = db.execute(text("SELECT key,label,topics,content,active FROM ithute_research_courses" + (" WHERE active" if active_only else "") + " ORDER BY label,key")).mappings().all()
    return [dict(r) for r in rows]

def save_course(db, payload, key=None):
    db.execute(text("LOCK TABLE ithute_research_courses IN SHARE ROW EXCLUSIVE MODE"))
    if db.execute(text("SELECT 1 FROM ithute_research_courses WHERE lower(label)=lower(:label) AND key<>:key"), {"label":payload.label,"key":key or ""}).scalar():
        raise HTTPException(409,"Course name already exists")
    if key is not None and not db.execute(text("SELECT 1 FROM ithute_research_courses WHERE key=:key"),{"key":key}).scalar():
        raise HTTPException(404,"Course not found")
    if not payload.active and not db.execute(text("SELECT 1 FROM ithute_research_courses WHERE active AND key<>:key"),{"key":key or ""}).scalar():
        raise HTTPException(422,"Keep at least one active course")
    if key is None:
        key = "course-" + str(uuid4())
    values = {"key":key,"label":payload.label,"topics":json.dumps(payload.topics),"content":payload.content,"active":payload.active}
    db.execute(text("""INSERT INTO ithute_research_courses(key,label,topics,content,active)
      VALUES (:key,:label,CAST(:topics AS jsonb),:content,:active)
      ON CONFLICT(key) DO UPDATE SET label=excluded.label,topics=excluded.topics,content=excluded.content,active=excluded.active,updated_at=now()"""),values)
    db.commit()
    return {"key":key}
