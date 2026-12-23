from datetime import date, datetime, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from pypdf import PdfReader

from utils.monitor_export import excel, pdf, prepare


def test_monitor_export_all_pages_and_safe_cells():
    when = datetime(2027, 2, 1, 12, tzinfo=timezone.utc)
    row = dict(student_id=1, term_id=2, term="First", start_date=date(2027, 1, 18),
               learner="=1+2", number="0001", parent="Parent & Guardian", room="Grade 1 A",
               published_at=when, delivery="sent", accepted_at=when, status="automatic",
               opened=None, downloaded=None, confirmed=None, auto_status=None, state=None,
               next_at=when, requested_at=None, reminded_at=None, auto_last_at=None,
               history=[], auto_count=0)
    rows = [dict(row, guardian=i, email=f"family{i}@example.org") for i in range(1, 32)]
    rows[-1].update(status="exhausted", auto_count=3, next_at=None)
    args = prepare(rows, 3, ZoneInfo("Africa/Maseru"))
    book = load_workbook(BytesIO(excel("Test", "Term 1", *args)))
    counts = dict(list(book["Summary"].values)[4:])
    assert counts["Published reports"] == 1 and counts["Parent-report pairs"] == 31
    assert counts["Scheduled"] == 30 and counts["Limit reached"] == 1
    activity = book["Parent activity"]
    assert activity.max_row == 35 and activity["A5"].data_type == "s"
    assert activity["B5"].value == "0001" and activity["I5"].value == "2027-02-01 14:00:00"
    assert book["Limit reached"]["F5"].value == "family31@example.org"
    pages = PdfReader(BytesIO(pdf("Test", "Term 1", *args))).pages
    assert len(pages) > 1 and "family31@example.org" in pages[-1].extract_text()
