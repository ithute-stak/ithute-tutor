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
    courses: list[str] = Field(min_length=1, max_length=100)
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


from uuid import UUID
from pydantic import field_validator

class ContactOptIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    response_id: UUID
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=30)
    adult: Literal[True]
    consent: Literal[True]

    @field_validator("phone")
    @classmethod
    def lesotho_phone(cls, value):
        import re
        value = re.sub(r"[ ()-]", "", value)
        if value.startswith("+266"):
            value = value[4:]
        elif value.startswith("266") and len(value) == 11:
            value = value[3:]
        if not re.fullmatch(r"[0-9]{8}", value):
            raise ValueError("Enter an eight-digit Lesotho phone number")
        return "+266" + value
