from dataclasses import dataclass
from functools import lru_cache
from html import escape
from io import BytesIO
import os
from pathlib import Path
import re
from threading import Lock
from typing import Literal

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Table, TableStyle

from app.settings import get_settings


PDF_LOCK = Lock()


@dataclass(frozen=True)
class ResumeDesign:
    color: str
    centered: bool
    decoration: Literal["header", "band", "section", "marker", "scholar", "banner", "portfolio"]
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
                bold = path.with_name("msyhbd.ttc") if path.name.lower() == "msyh.ttc" else None
                bold_name = "ResumeCJK"
                if bold and bold.is_file():
                    pdfmetrics.registerFont(TTFont("ResumeCJKBold", str(bold)))
                    bold_name = "ResumeCJKBold"
                pdfmetrics.registerFontFamily("ResumeCJK", normal="ResumeCJK", bold=bold_name)
                return "ResumeCJK"
            except TTFError:
                continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdfmetrics.registerFontFamily("STSong-Light", normal="STSong-Light", bold="STSong-Light")
    return "STSong-Light"


def structured_section(label, value, styles, width, accent, decoration):
    heading = Paragraph(f"<b>{label}</b>", styles["section"])
    if decoration == "scholar":
        yield heading
        rule = HRFlowable(width="100%", thickness=1.25, color=accent, spaceAfter=5)
        rule.keepWithNext = True
        yield rule
    else:
        shaded = decoration == "portfolio"
        title = Table([[heading]], colWidths=[width], style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), HexColor("#e8f2ef") if shaded else accent),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        title.spaceBefore, title.spaceAfter, title.keepWithNext = 10, 6, True
        yield title

    for raw in value.splitlines():
        line = raw.strip()
        if not line:
            continue
        bullet = re.match(r"^(?:[•➢]\s*|[-*]\s+)", line)
        if bullet:
            content = line[bullet.end():]
            prefix, sep, remainder = content.partition("：")
            markup = f"<b>{escape(prefix + sep)}</b>{escape(remainder)}" if sep and len(prefix) <= 12 else escape(content)
            yield Paragraph(markup, styles["bullet"], bulletText="•")
        elif label in {"教育经历", "实习与工作经历", "项目经历", "科研经历"} and ("｜" in line or " | " in line):
            fields = re.split(r"\s*｜\s*|\s+\|\s+", line, maxsplit=2)
            left, right = " · ".join(fields[:-1]), fields[-1]
            entry = Table([[Paragraph(f"<b>{escape(left)}</b>", styles["entry"]),
                            Paragraph(escape(right), styles["metadata"])]], colWidths=[width * .68, width * .32],
                          splitInRow=1, style=TableStyle([
                              ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 2),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                          ]))
            yield entry
        else:
            yield Paragraph(escape(line), styles["body"])


def render_resume(
    design: ResumeDesign, name: str, position: str, contacts: list[str], sections: list[tuple[str, str]],
) -> bytes:
    with PDF_LOCK:
        font = resume_font()
        accent = HexColor(design.color)
        alignment = TA_CENTER if design.centered else TA_LEFT
        ink = HexColor("#243246")
        muted = HexColor("#485970")
        structured = design.decoration in {"scholar", "banner", "portfolio"}
        dark_header = design.decoration == "banner"
        margin = (14 if structured else 17) * mm
        width = A4[0] - 2 * margin - 12
        styles = {
            "name": ParagraphStyle("resume-name", fontName=font, fontSize=design.name_size, leading=design.name_size + 8,
                                   textColor=white if dark_header else accent, alignment=alignment, wordWrap="CJK", spaceAfter=4, keepWithNext=True),
            "role": ParagraphStyle("resume-role", fontName=font, fontSize=12, leading=18,
                                   textColor=white if dark_header else ink, alignment=alignment, wordWrap="CJK", spaceAfter=4, keepWithNext=True),
            "contact": ParagraphStyle("resume-contact", fontName=font, fontSize=10, leading=15,
                                      textColor=white if dark_header else muted, alignment=alignment, wordWrap="CJK", keepWithNext=True),
            "section": ParagraphStyle("resume-section", fontName=font, fontSize=13, leading=18,
                                      textColor=white if dark_header else accent,
                                      spaceBefore=design.section_gap, spaceAfter=3, keepWithNext=True),
            "body": ParagraphStyle("resume-body", fontName=font, fontSize=10.5, leading=15, textColor=ink,
                                   wordWrap="CJK", spaceAfter=4),
        }
        styles["bullet"] = ParagraphStyle("resume-bullet", parent=styles["body"], leftIndent=14,
                                           bulletIndent=1, bulletFontName=font, bulletFontSize=8)
        styles["entry"] = ParagraphStyle("resume-entry", parent=styles["body"], fontSize=11, rightIndent=8)
        styles["metadata"] = ParagraphStyle("resume-meta", parent=styles["body"], alignment=TA_RIGHT,
                                             textColor=accent, fontSize=9.5)
        header = [Paragraph(f"<b>{escape(name)}</b>" if structured else escape(name), styles["name"])]
        if position:
            header.append(Paragraph(escape(position), styles["role"]))
        if contacts:
            header.append(Paragraph(escape("  |  ".join(contacts)), styles["contact"]))
        if dark_header:
            story = [Table([[header]], colWidths=[width], style=TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), accent), ("LEFTPADDING", (0, 0), (-1, -1), 16),
                ("TOPPADDING", (0, 0), (-1, -1), 12), ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ]))]
        else:
            story = header
        if design.decoration in {"header", "band"}:
            story.append(HRFlowable(width="100%", color=accent, thickness=1.2, spaceBefore=10, spaceAfter=4))
        for label, value in sections:
            if value and structured:
                story.extend(structured_section(label, value, styles, width, accent, design.decoration))
            elif value:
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
        document = SimpleDocTemplate(output, pagesize=A4, leftMargin=margin, rightMargin=margin,
                                     topMargin=(11 if structured else 15) * mm, bottomMargin=15 * mm, title=name + "的简历")
        document.build(story, onFirstPage=page_details, onLaterPages=page_details)
        return output.getvalue()
