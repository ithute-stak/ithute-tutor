"""Private monitoring exports. Only explicitly selected fields leave Tutor."""
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, LongTable, TableStyle, Spacer

LABELS = dict(sent="Accepted", link="Link accepted", failed="Failed", queued="Queued",
              cancelled="Cancelled", retrying="Retry pending", automatic="Automatic",
              manual="Manual", exhausted="Limit reached", off="No schedule", paused="Paused",
              blocked="Check delivery", ineligible="Check access", seen="Activity recorded",
              unlinked="No guardian")
NOTE = ("Mail acceptance does not confirm inbox delivery. Opens and downloads cover Tutor only. "
        "History covers the latest publication. Older copies may lack detailed events.")


def flags(r):
    state = r["delivery"]
    return {
        "all": True, "accepted": state in ("sent", "link"), "failed": state == "failed",
        "queued": state == "queued", "cancelled": state == "cancelled", "missing": not state,
        "opened": bool(r["opened"]), "downloaded": bool(r["downloaded"]),
        "confirmed": bool(r["confirmed"]), "waiting": bool(r["guardian"] and not (
            r["opened"] or r["downloaded"] or r["confirmed"])),
        "scheduled": bool(r["next_at"]), "exhausted": r["status"] == "exhausted",
        "unlinked": not r["guardian"], "reminder": "failed" in (r["auto_status"], r["state"]),
    }


METRICS = dict(accepted="Mail accepted", queued="Mail queued", failed="Delivery failed",
               cancelled="Delivery cancelled", missing="No email recorded", opened="Opened",
               downloaded="Downloaded", confirmed="Confirmed", waiting="Awaiting activity",
               scheduled="Scheduled", exhausted="Limit reached", reminder="Reminder failed",
               unlinked="No guardian")
IDENTITY = ["Learner", "Admission no.", "Class", "Term", "Parent", "Email"]
FIELDS = IDENTITY + ["Published", "Delivery", "Accepted at", "First opened", "First download",
                     "Confirmed", "Reminder status", "Attempts", "Limit", "Next reminder",
                     "Last request", "Last reminder accepted", "Last automatic attempt"]
EVENTS = IDENTITY + ["Time", "Kind", "Attempt", "Outcome"]


def prepare(rows, limit, zone):
    def stamp(value):
        if not value:
            return ""
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return value.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")

    summary = [("Published reports", len({(r["term_id"], r["student_id"]) for r in rows})),
               ("Parent-report pairs", sum(bool(r["guardian"]) for r in rows))]
    counts = dict.fromkeys(METRICS, 0)
    activity, history = [], []
    for r in rows:
        matches = flags(r)
        for key in counts:
            counts[key] += matches[key]
        who = [r["learner"], r["number"], r["room"] or "Unassigned",
               f'{r["term"]} · {r["start_date"].year}', r["parent"] or "No guardian", r["email"] or ""]
        activity.append(who + [stamp(r["published_at"]), LABELS.get(r["delivery"], "No email recorded"),
                               stamp(r["accepted_at"]), stamp(r["opened"]), stamp(r["downloaded"]),
                               stamp(r["confirmed"]), LABELS[r["status"]], r["auto_count"] or 0,
                               limit, stamp(r["next_at"]), stamp(r["requested_at"]),
                               stamp(r["reminded_at"]), stamp(r["auto_last_at"])])
        for e in r["history"] or []:
            history.append(who + [stamp(e["at"]), LABELS[e["kind"]], e["attempt"] or "",
                                  LABELS.get(e["status"], e["status"])])
    summary.extend((METRICS[k], n) for k, n in counts.items())
    return summary, activity, history


def excel(title, subtitle, summary, activity, history):
    book = Workbook()
    book.remove(book.active)
    for name, headings, records in [
        ("Summary", ["Metric", "Count"], summary),
        ("Parent activity", FIELDS, activity),
        ("Reminder history", EVENTS, history),
        ("Limit reached", FIELDS, [r for r in activity if r[12] == LABELS["exhausted"]]),
    ]:
        sheet = book.create_sheet(name)
        sheet.freeze_panes = "B5"
        sheet.sheet_view.showGridLines = False
        for i, row in enumerate([[title], [subtitle], [NOTE], headings, *records], 1):
            for j, value in enumerate(row, 1):
                cell = sheet.cell(i, j, value)
                if isinstance(value, str):
                    cell.data_type = "s"  # Never interpret names as Excel formulas.
                if i in (1, 4):
                    cell.fill = PatternFill("solid", fgColor="153847" if i == 1 else "087F75")
                    cell.font = Font(color="FFFFFF", bold=True)
                if i > 4 and i % 2:
                    cell.fill = PatternFill("solid", fgColor="EAF6F5")
                cell.alignment = Alignment(vertical="center", wrap_text=True)
        for i in range(1, 4):
            sheet.merge_cells(start_row=i, end_row=i, start_column=1, end_column=len(headings))
            sheet.row_dimensions[i].height = 44 if i == 3 else 32
        for j, field in enumerate(headings, 1):
            width = 38 if field in ("Email", "Parent", "Learner", "Metric") else 26
            sheet.column_dimensions[get_column_letter(j)].width = 50 if name == "Summary" else width
        if records:
            sheet.auto_filter.ref = f"A4:{get_column_letter(len(headings))}{4+len(records)}"
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def pdf(title, subtitle, summary, activity, history):
    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=26, rightMargin=26,
                            topMargin=26, bottomMargin=36, title="Report card monitoring")
    dark, teal = "#153847", "#087F75"
    story = []

    def para(value, size=8, color=dark, bold=False):
        style = ParagraphStyle("text", fontName="Helvetica-Bold" if bold else "Helvetica",
                               textColor=colors.HexColor(color), fontSize=size, leading=size+3)
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def table(header, body, widths):
        cells = [[para(h, 8, "#FFFFFF", True) for h in header]]
        cells.extend([para(v) for v in row] for row in body)
        story.append(LongTable(cells, colWidths=widths, repeatRows=1, splitInRow=1, style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(teal)),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#EAF6F5"), colors.white]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ])))
        story.append(Spacer(1, 12))

    story.extend([para(title, 16, dark, True), para(subtitle, 10, teal), Spacer(1, 10)])
    for offset in range(0, len(summary), 5):
        chunk = summary[offset:offset+5]
        table([key for key, _ in chunk], [[n for _, n in chunk]], [155]*5)
    story.extend([para(NOTE), Spacer(1, 10)])

    def learner(r):
        return f"{r[0]} · {r[1]}\n{r[2]} · {r[3]}"

    def parent(r):
        return f"{r[4]}\n{r[5]}"

    def detail(r):
        events = "\n".join(f"{k} {r[i]}" for i, k in [(9,"Opened"),(10,"Downloaded"),(11,"Confirmed")] if r[i])
        return [learner(r), parent(r), f"Published {r[6]}\n{r[7]} {r[8]}",
                events or ("No guardian" if r[12] == "No guardian" else "Awaiting activity"),
                f"{r[12]} · {r[13]}/{r[14]}\nNext {r[15] or '—'}"]

    table(["Learner and term", "Parent", "Delivery", "Portal activity", "Automatic attempts"],
          [detail(r) for r in activity], [160, 165, 145, 165, 140])
    if history:
        table(["Learner and term", "Parent", "Reminder history", "Type", "Attempt", "Outcome"],
              [[learner(r), parent(r), *r[6:]] for r in history], [175, 175, 140, 95, 75, 115])
    else:
        story.append(para("No detailed reminder events recorded."))

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(32, 18, "Ithute Tutor   /   Confidential parent activity")
        canvas.drawRightString(808, 18, f"Page {doc.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
