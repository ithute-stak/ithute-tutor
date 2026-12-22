from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from database.multi_tenant_school_management.models import School


def school_today(db, school_id):
    try:
        zone = ZoneInfo(db.get(School, school_id).timezone or "Africa/Maseru")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(409, "Review the time zone in school settings.") from exc
    return datetime.now(zone).date()
