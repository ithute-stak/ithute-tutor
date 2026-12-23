"""Render a private approval letter without fetching remote logos or saving files."""
from io import BytesIO
from pathlib import Path
import re

import reportlab
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

fonts = Path(reportlab.__file__).parent / "fonts"
for name, filename in [("Tutor", "Vera.ttf"), ("TutorBold", "VeraBd.ttf")]:
    pdfmetrics.registerFont(TTFont(name, str(fonts / filename)))


def render_letter(school, application, grade, year, issued):
    output = BytesIO()
    pdf = Canvas(output, pagesize=A4, pageCompression=1)
    width, height = A4
    navy, teal, grey = "#103347", "#00796C", "#465D68"
    pdf.setTitle("Admission letter")
    pdf.setAuthor("Ithute Tutor")

    def line(x, y, value, size=11, color=navy, bold=False):
        pdf.setFillColor(color)
        pdf.setFont("TutorBold" if bold else "Tutor", size)
        pdf.drawString(x, y, value)

    def paragraph(y, value, size=11, bold=False, color=navy):
        font = "TutorBold" if bold else "Tutor"
        # Wrap even a single unbroken name wider than the text area.
        words = []
        for word in str(value).split():
            part = ""
            for char in word:
                if pdfmetrics.stringWidth(part + char, font, size) > width - 100:
                    words.append(part)
                    part = ""
                part += char
            words.append(part)
        for part in simpleSplit(" ".join(words), font, size, width - 100):
            if y < 95:
                pdf.showPage()
                y = height - 65
            line(50, y, part, size, color, bold)
            y -= size * 1.55
        return y

    pdf.setFillColor(navy)
    pdf.rect(0, height - 104, width, 104, stroke=0, fill=1)
    pdf.setFillColor(teal)
    pdf.rect(0, height - 109, width, 5, stroke=0, fill=1)
    line(50, height - 36, "ITHUTE TUTOR    /    ADMISSIONS", 10, "#80E1CD", True)
    line(50, height - 79, "Admission letter", 25, "#FFFFFF", True)
    y = paragraph(height - 150, school.name, 16, True)
    y = paragraph(y - 3, "Approved on " + issued.strftime("%d %B %Y"), 10, color=grey)
    y = paragraph(y - 22, "Dear parent or guardian,")
    y = paragraph(y - 10, "We are pleased to confirm that the school has approved the following application for admission.")
    learner = f"{application.applicant_first_name} {application.applicant_last_name}"
    grade = re.sub(r"^Grade-(R|[0-9]+)$", r"Grade \1", grade)
    for label, value in [("Learner", learner), ("Grade", grade), ("Academic year", year),
                         ("Application reference", application.id)]:
        y = paragraph(y - 12, label.upper(), 9, True, teal)
        y = paragraph(y - 2, value, 11, True)
    y = paragraph(y - 18, "Please keep this letter and quote the application reference when contacting the school. The school will confirm class placement and the start date separately.")
    y = paragraph(y - 18, "Admissions office", 11, True)
    if school.email:
        paragraph(y, school.email, 10, color=grey)
    pdf.setStrokeColor("#C8DCD9")
    pdf.line(50, 65, width - 50, 65)
    line(50, 43, "Private school record    /    Generated electronically by Ithute Tutor", 9, grey)
    pdf.save()
    return output.getvalue()
