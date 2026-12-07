from collections import Counter
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

DISTRICTS = ("Maseru", "Leribe", "Berea", "Botha-Bothe", "Mafeteng", "Mohale's Hoek", "Quthing", "Qacha's Nek", "Thaba-Tseka", "Mokhotlong")
COURSES = ("Computer literacy", "Programming", "Web development", "Mobile development", "Cybersecurity", "AI", "Graphic design", "Networking", "Hardware repair", "Digital business", "Other")
CAMPUSES = ("Maseru", "Hlotse", "Maputsoe", "Teyateyaneng", "Botha-Bothe", "Mafeteng", "Mohale's Hoek", "Quthing", "Qacha's Nek", "Thaba-Tseka", "Mokhotlong", "Other", "Not applicable")

class Survey(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    district: str
    town: str = Field(min_length=2, max_length=100)
    campus: str
    courses: list[str] = Field(min_length=1, max_length=11)
    mode: Literal["online", "physical", "hybrid"]
    budget: Literal["under200", "200-399", "400-599", "600-999", "1000+", "unsure"]
    schedule: Literal["weekday", "evening", "weekend", "flexible"]
    device: Literal["computer", "phone", "none"]
    internet: Literal["reliable", "limited", "none"]
    readiness: Literal["ready", "later", "exploring"]
    consent: Literal[True]

def aggregate(rows):
    counts = {key: Counter() for key in ("district", "campus", "courses", "mode", "budget", "schedule", "device", "internet", "readiness", "ready_campus")}
    for row in rows:
        for key in ("district", "mode", "budget", "schedule", "device", "internet", "readiness"):
            counts[key][row[key]] += 1
        counts["courses"].update(row["courses"])
        if row["mode"] != "online":
            counts["campus"][row["campus"]] += 1
            if row["readiness"] == "ready":
                counts["ready_campus"][row["campus"]] += 1
    return {"total": len(rows), **{key: dict(value.most_common()) for key, value in counts.items()}}
