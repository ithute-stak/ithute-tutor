"""Print only the approved school's embedded artwork. Never resolve remote URLs."""
from base64 import b64decode
from io import BytesIO

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas


def render(school, card, identity, period, style, draft, attendance, position):
    out = BytesIO()
    pdf = Canvas(out, pagesize=A4, invariant=1)
    pdf.setTitle(card["report_title"])
    width, height = A4
    ink, muted = HexColor("#163447"), HexColor("#486174")
    primary, accent = HexColor(style.primary), HexColor(style.accent)
    left, right = 36, width - 36
    span = right - left

    def image(data, x, y, w, h):
        if data:
            pdf.drawImage(ImageReader(BytesIO(b64decode(data))), x, y, w, h,
                          preserveAspectRatio=True, mask="auto")

    def label(x, y, value, size=10, color=ink, bold=False, limit=0):
        font = "Helvetica-Bold" if bold else "Helvetica"
        if limit:
            size = min(size, size * limit / max(1, stringWidth(value, font, size)))
        pdf.setFont(font, size)
        pdf.setFillColor(color)
        pdf.drawString(x, y, value)

    def header():
        pdf.setFillColor(primary)
        pdf.rect(0, height-109, width, 109, fill=1, stroke=0)
        pdf.setFillColor(accent)
        pdf.rect(0, height-114, width, 5, fill=1, stroke=0)
        x = left
        if style.logo:
            pdf.setFillColor(white)
            pdf.roundRect(left, height-89, 68, 68, 7, fill=1, stroke=0)
            image(style.logo, left+4, height-85, 60, 60)
            x += 83
        text = ink if .299*primary.red + .587*primary.green + .114*primary.blue > .55 else white
        label(x, height-33, school, 13, text, True, right-x)
        label(x, height-63, card["report_title"], 22, text, True, right-x)
        label(x, height-87, period, 10, text, False, right-x)
        label(left, 25, "Private learner record   /   Ithute Tutor", 9, muted)
        label(right-44, 25, f"Page {pdf.getPageNumber()}", 9, muted)
        label(left, height-140, identity[0], 14, ink, True, span-180)
        label(right-170, height-140, identity[1], 10, muted, False, 170)
        return height-166

    y = header()

    def row(name, value, strong=False):
        nonlocal y
        if y < 65:
            pdf.showPage()
            y = header()
        pdf.setFillColor(HexColor("#e7f1f3" if strong else "#f5f8fa"))
        pdf.rect(left, y-7, span, 23, fill=1, stroke=0)
        label(left+8, y, name, 10, ink, strong, span-193)
        label(right-175, y, value, 10, ink, True, 166)
        y -= 26

    def percent(score, grade=None):
        return "No score" if score is None else f"{score:.2f}%" + (f" / {grade}" if grade else "")

    if card["template"] == "detailed":
        row("Subjects reported", str(len(card["subjects"])))
    if card["template"] != "summary":
        for subject in sorted(card["subjects"], key=lambda s: s["subject"]):
            title = subject["subject"]
            if card["template"] == "detailed":
                title += f'   ({subject["assessments_count"]} scored)'
            row(title, percent(subject["percentage"], subject["grade"]))
    row("Term average", percent(card["overall_percentage"], card["overall_grade"]), True)
    from utils.term_indicators import lines as indicator_lines
    for title,value in indicator_lines(card):
        row(title,value)
    if card["annual_average"] is not None:
        row("Annual average", percent(card["annual_average"]))
    if card["promotion"]:
        row("Promotion recommendation", card["promotion"])
    if position:
        row("Class position", position)
    if attendance is not None:
        row("Attendance", f"{sum(attendance.values())} days recorded")
        row("   ".join(f"{k.title()} {attendance.get(k, 0)}" for k in ("present","late","absent","excused")), "")

    for title, body in [("School note", card["report_note"]), ("Teacher comment", draft.teacher.comment),
                        ("Principal comment", draft.principal.comment)]:
        if not body:
            continue
        lines = []
        for paragraph in body.splitlines():
            line = ""
            for ch in paragraph:
                if stringWidth(line+ch, "Helvetica", 10) > span-6:
                    split = line.rfind(" ")
                    if split <= 0:
                        split = len(line)
                    lines.append(line[:split])
                    line = line[split:].lstrip()
                line += ch
            lines.append(line)
        if y < 85 + min(25, len(lines))*14:
            pdf.showPage()
            y = header()
        label(left, y, title, 11, ink, True)
        y -= 17
        for line in lines:
            if y < 54:
                pdf.showPage()
                y = header()
            label(left, y, line)
            y -= 14
        y -= 10
    if y < 137:
        pdf.showPage()
        y = header()
    for x, title, sign in [(left, "Teacher", draft.teacher), (left+span/2+15, card["signature"] or "Principal", draft.principal)]:
        image(sign.image, x, y-49, 146, 47)
        pdf.setStrokeColor(accent)
        pdf.line(x, y-52, x+span/2-20, y-52)
        label(x, y-68, title, 10, muted, True, span/2-22)
        label(x, y-82, sign.name, 10, ink, False, span/2-22)
    pdf.save()
    return out.getvalue()
