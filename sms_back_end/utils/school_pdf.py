"""Generate authenticated school documents in memory."""
from io import BytesIO
from fastapi import Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import simpleSplit


def document(school, title, subtitle, lines, filename):
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=A4)
    pdf.setTitle(title)
    width, height = A4

    def header():
        pdf.setFillColor(colors.HexColor("#103347"))
        pdf.rect(0, height-125, width, 125, fill=1, stroke=0)
        pdf.setFillColor(colors.white)
        pdf.setFont("Helvetica-Bold", 13)
        pdf.drawString(38, height-36, school.name[:65])
        pdf.setFont("Helvetica-Bold", 22)
        pdf.drawString(38, height-78, title)
        pdf.setFont("Helvetica", 10)
        pdf.drawString(38, height-103, subtitle[:95])
        pdf.setFillColor(colors.HexColor("#103347"))
        pdf.drawString(38, 28, "Ithute Tutor   /   Private school record")
        pdf.drawRightString(width-38, 28, str(pdf.getPageNumber()))
        return height-158

    y = header()
    for label, value in lines:
        parts = simpleSplit(str(label), "Helvetica", 11, width-245) or [""]
        if y - len(parts)*15 < 54:
            pdf.showPage()
            y = header()
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawRightString(width-38, y, str(value))
        pdf.setFont("Helvetica", 11)
        for part in parts:
            pdf.drawString(38, y, part)
            y -= 15
        pdf.setStrokeColor(colors.HexColor("#dae5ea"))
        pdf.line(38, y, width-38, y)
        y -= 20
    pdf.save()
    return Response(buffer.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"',
                             "Cache-Control": "private, no-store"})
