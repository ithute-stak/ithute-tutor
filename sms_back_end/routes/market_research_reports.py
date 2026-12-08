"""Aggregate-only exports; never expose contact information in market reports."""
from io import BytesIO
from fastapi import Response
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from xml.sax.saxutils import escape

LABELS = {"ready_campus": "Ready to attend campus", "campus": "Preferred physical campuses", "district": "District demand", "courses": "Course interest", "mode": "Learning mode", "budget": "Monthly tuition", "schedule": "Schedule", "device": "Device access", "internet": "Internet access", "readiness": "Enrolment readiness"}

def report_rows(summary):
    filters = summary.get("filters", {})
    yield ("From: " + (filters.get("start") or "All dates"), "")
    yield ("To: " + (filters.get("end") or "All dates"), "")
    yield ("District: " + (filters.get("district") or "All districts"), "")
    yield ("Total responses", summary["total"])
    yield ("Contact opt-ins", summary["contact_opt_ins"])
    for key, label in LABELS.items():
        yield (label, "")
        yield from sorted(summary[key].items(), key=lambda item: (-item[1], item[0]))

    for period, values in summary.get("trends", {}).items():
        yield (period.title() + " responses", "")
        yield from sorted(values.items())

def export(summary, kind):
    out = BytesIO()
    if kind == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Market research"
        ws.append(["Ithute School — Market research", "Count"])
        ws.append(["Self-reported responses; not confirmed enrolments", ""])
        for row in report_rows(summary):
            ws.append(row)
        ws.column_dimensions["A"].width = 56
        ws.column_dimensions["B"].width = 18
        for cell in ws[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="087F75")
        ws.freeze_panes = "A3"
        wb.save(out)
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        styles = getSampleStyleSheet()
        story = [Paragraph("Ithute School | Market Research", styles["Title"]), Paragraph("Self-reported responses; not confirmed enrolments. No contact details included.", styles["BodyText"]), Spacer(1, 12)]
        rows = [["Metric", "Count"]]
        for label, count in report_rows(summary):
            rows.append([Paragraph(escape(str(label)), styles["BodyText"]), str(count)])
        table = Table(rows, colWidths=[410, 75], repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#087f75")), ("TEXTCOLOR", (0,0), (-1,0), colors.white), ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#f0f5f3")]), ("VALIGN", (0,0), (-1,-1), "TOP")]))
        story.append(table)
        SimpleDocTemplate(out).build(story)
        mime = "application/pdf"
    return Response(out.getvalue(), media_type=mime, headers={"Content-Disposition": f'attachment; filename="ithute-market-research.{kind}"', "Cache-Control": "no-store"})
