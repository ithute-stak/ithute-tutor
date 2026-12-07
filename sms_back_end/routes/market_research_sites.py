"""Field assessments are administrator-entered, not inferred from survey data."""
from datetime import date
from decimal import Decimal, ROUND_CEILING
from pydantic import BaseModel, ConfigDict, Field, field_validator
from routes.market_research_schema import CAMPUSES

class SiteAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    campus: str
    site_name: str = Field(min_length=2, max_length=120)
    monthly_rent: int = Field(ge=0, le=1000000)
    monthly_other_cost: int = Field(ge=0, le=1000000)
    capacity: int = Field(ge=1, le=10000)
    transport_score: int = Field(ge=1, le=5)
    evidence: str = Field(min_length=10, max_length=1000)
    observed_on: date

    @field_validator("campus")
    @classmethod
    def named_campus(cls, v):
        if v not in CAMPUSES or v in ("Other", "Not applicable"):
            raise ValueError("Select a named campus")
        return v

def feasibility(site, fee):
    cost = site["monthly_rent"] + site["monthly_other_cost"]
    required = int((Decimal(cost) / Decimal(fee)).to_integral_value(rounding=ROUND_CEILING))
    return {"monthly_cost": cost, "break_even_students": required,
            "capacity_sufficient": required <= site["capacity"],
            "monthly_capacity_revenue": site["capacity"] * fee}
