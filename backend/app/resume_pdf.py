from dataclasses import dataclass
from functools import lru_cache
from html import escape
from io import BytesIO
import os
from pathlib import Path
from threading import Lock
from typing import Literal

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate

from app.settings import get_settings


PDF_LOCK = Lock()


@dataclass(frozen=True)
class ResumeDesign:
    color: str
    centered: bool
    decoration: Literal["header", "band", "section", "marker"]
    name_size: int = 26
    section_gap: int = 11


@lru_cache(maxsize=1)
def resume_font() -> str:
    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (
        get_settings().resume_font,
        windows_fonts / "msyh.ttc",
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
    )
    for path in candidates:
        if path and path.is_file():
            try:
                pdfmetrics.registerFont(TTFont("ResumeCJK", str(path)))
                return "ResumeCJK"
            except TTFError:
                continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def render_resume(
    design: ResumeDesign, name: str, position: str, contacts: list[str], sections: list[tuple[str, str]],
) -> bytes:
    with PDF_LOCK:
        font = resume_font()
        accent = HexColor(design.color)
        alignment = TA_CENTER if design.centered else TA_LEFT
        ink = HexColor("#243246")
        muted = HexColor("#485970")
        styles = {
            "name": ParagraphStyle("resume-name", fontName=font, fontSize=design.name_size, leading=design.name_size + 8,
                                   textColor=accent, alignment=alignment, wordWrap="CJK", spaceAfter=4, keepWithNext=True),
            "role": ParagraphStyle("resume-role", fontName=font, fontSize=12, leading=18,
                                   textColor=ink, alignment=alignment, wordWrap="CJK", spaceAfter=4, keepWithNext=True),
            "contact": ParagraphStyle("resume-contact", fontName=font, fontSize=10, leading=15,
                                      textColor=muted, alignment=alignment, wordWrap="CJK", keepWithNext=True),
            "section": ParagraphStyle("resume-section", fontName=font, fontSize=13, leading=20, textColor=accent,
                                      spaceBefore=design.section_gap, spaceAfter=3, keepWithNext=True),
            "body": ParagraphStyle("resume-body", fontName=font, fontSize=10.5, leading=16, textColor=ink,
                                   wordWrap="CJK", spaceAfter=4),
        }
        story = [Paragraph(escape(name), styles["name"])]
        if position:
            story.append(Paragraph(escape(position), styles["role"]))
        if contacts:
            story.append(Paragraph(escape("  |  ".join(contacts)), styles["contact"]))
        if design.decoration in {"header", "band"}:
            story.append(HRFlowable(width="100%", color=accent, thickness=1.2, spaceBefore=10, spaceAfter=4))
        for label, value in sections:
            if value:
                story.append(Paragraph(label, styles["section"]))
                if design.decoration in {"section", "marker"}:
                    short_rule = design.decoration == "marker"
                    rule = HRFlowable(width="12%" if short_rule else "100%", color=accent,
                                      thickness=2 if short_rule else 0.6, hAlign="LEFT", spaceAfter=5)
                    rule.keepWithNext = True
                    story.append(rule)
                story.extend(Paragraph(escape(line.strip()), styles["body"]) for line in value.splitlines() if line.strip())

        def page_details(canvas, document):
            if design.decoration == "band":
                canvas.setFillColor(accent)
                canvas.rect(0, A4[1] - 4 * mm, A4[0], 4 * mm, fill=1, stroke=0)
            if document.page > 1:
                canvas.setFillColor(muted)
                canvas.setFont(font, 9)
                canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, str(document.page))

        output = BytesIO()
        document = SimpleDocTemplate(output, pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm,
                                     topMargin=15 * mm, bottomMargin=15 * mm, title=name + "的简历")
        document.build(story, onFirstPage=page_details, onLaterPages=page_details)
        return output.getvalue()
