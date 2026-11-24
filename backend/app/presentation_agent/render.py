from io import BytesIO
import re
from unicodedata import east_asian_width

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Pt
from pydantic import BaseModel

from app.presentation_agent.models import EditableText, Outline, PresentationDocument, document_fields


SLIDE_WIDTH = 1280
SLIDE_HEIGHT = 720
FONT = "Microsoft YaHei"
NAVY = "#142748"
INK = "#203450"
MUTED = "#48617C"
TEAL = "#087C74"
RULE = "#D4E1EC"
PAPER = "#FFFFFF"
WORD = re.compile(r"[A-Za-z0-9]+(?:[-._'][A-Za-z0-9]+)*|\s+|.")
CLOSING_MARKS = "，。！？、；：）】》」』…,.!?;:)]}"


class Element(BaseModel):
    x: int
    y: int
    width: int
    height: int
    color: str
    lines: list[str] | None = None
    font_size: int = 0
    line_height: int = 0
    bold: bool = False
    editable: EditableText | None = None


class Slide(BaseModel):
    title: str
    background: str
    elements: list[Element]


def wrap_lines(value: str, font_size: int, width: int) -> list[str]:
    # Conservative width estimates keep explicit line breaks usable across PowerPoint and browsers.
    def measure(chunk: str) -> float:
        return sum(font_size * (1.0 if east_asian_width(character) in {"W", "F", "A"} or character in "WMmw" else 0.68)
                   for character in chunk)

    lines = []
    line = ""
    occupied = 0.0
    normal_width = width - font_size
    for token in WORD.findall(value):
        pieces = token if measure(token) > normal_width else [token]
        for piece in pieces:
            if not line and piece.isspace():
                continue
            size = measure(piece)
            limit = width if piece in CLOSING_MARKS else normal_width
            if line and occupied + size > limit:
                line = line.rstrip()
                carry = line[max(0, len(line.rstrip(CLOSING_MARKS)) - 1):] if piece in CLOSING_MARKS else ""
                previous = line.removesuffix(carry).rstrip()
                if previous:
                    lines.append(previous)
                line = carry
                occupied = measure(carry)
            if line or not piece.isspace():
                line += piece
                occupied += size
    if line:
        lines.append(line.rstrip())
    return lines


def text(
    value: str, x: int, y: int, width: int, height: int, font_size: int, color: str, *,
    bold: bool = False, editable: EditableText | None = None,
) -> Element:
    while True:
        lines = wrap_lines(value, font_size, width)
        line_height = round(font_size * 1.24)
        if len(lines) * line_height <= height or font_size <= 12:
            break
        font_size -= 1
    return Element(x=x, y=y, width=width, height=height, color=color, lines=lines,
                   font_size=font_size, line_height=line_height, bold=bold, editable=editable)


def rectangle(x: int, y: int, width: int, height: int, color: str) -> Element:
    return Element(x=x, y=y, width=width, height=height, color=color)


def build_slides(outline: Outline, points: list[list[str]], *, agenda_title: str = "目录") -> list[Slide]:
    document = PresentationDocument(outline=outline, points=points, agenda_title=agenda_title)
    fields = document_fields(document)
    topics = [(section_index, section.title, topic_index, topic)
              for section_index, section in enumerate(outline.sections) for topic_index, topic in enumerate(section.topics)]
    cover_title = text(outline.title, 90, 157, 1090, 258, 62, PAPER, bold=True, editable=fields["title"])
    cover = [rectangle(90, 118, 76, 7, "#66DED0"), cover_title]
    if outline.subtitle:
        subtitle_y = cover_title.y + len(cover_title.lines or []) * cover_title.line_height + 22
        cover.append(text(outline.subtitle, 91, subtitle_y, 1000, 127, 28, "#C6E0EE", editable=fields["subtitle"]))

    agenda = [text(agenda_title, 88, 61, 1100, 80, 54, NAVY, bold=True, editable=fields["agenda"])]
    for index, section in enumerate(outline.sections, 1):
        y = 155 + (index - 1) * 80
        agenda.extend([
            rectangle(88, y + 55, 1100, 1, RULE),
            text(f"{index:02d}", 90, y + 5, 95, 42, 26, TEAL, bold=True),
            text(section.title, 200, y + 4, 975, 48, 30, INK, bold=True, editable=fields[f"section.{index - 1}"]),
        ])
    slides = [Slide(title=outline.title, background=NAVY, elements=cover), Slide(title=agenda_title, background=PAPER, elements=agenda)]

    for page, ((section_index, section_title, topic_index, title), items) in enumerate(zip(topics, document.points, strict=True)):
        elements = [
            rectangle(0, 0, SLIDE_WIDTH, 7, TEAL),
            text(f"{section_index + 1:02d}  {section_title}", 88, 55, 1095, 40, 24, TEAL,
                 bold=True, editable=fields[f"section.{section_index}"]),
            text(title, 88, 105, 1105, 115, 46, NAVY, bold=True, editable=fields[f"topic.{section_index}.{topic_index}"]),
            rectangle(88, 225, 1100, 1, RULE),
            text(f"{page + 3:02d}", 1130, 666, 76, 30, 17, MUTED),
        ]
        for index, point in enumerate(items):
            y = 255 + index * 97
            elements.extend([
                rectangle(89, y + 11, 10, 10, TEAL),
                text(point, 119, y, 1065, 86, 28, INK, editable=fields[f"point.{page}.{index}"]),
            ])
        slides.append(Slide(title=title, background=PAPER, elements=elements))
    return slides


def rgb(color: str) -> RGBColor:
    return RGBColor.from_string(color.removeprefix("#").upper())


def emu(px: int) -> Emu:
    return Emu(px * 9525)


def export_pptx(slides: list[Slide], title: str) -> bytes:
    presentation = Presentation()
    presentation.core_properties.title = title
    presentation.slide_width = emu(SLIDE_WIDTH)
    presentation.slide_height = emu(SLIDE_HEIGHT)
    for page in slides:
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = rgb(page.background)
        for element in page.elements:
            position = (emu(element.x), emu(element.y), emu(element.width), emu(element.height))
            if element.lines is None:
                shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *position)
                shape.fill.solid()
                shape.fill.fore_color.rgb = rgb(element.color)
                shape.line.fill.background()
                shape._element.spPr.append(OxmlElement("a:effectLst"))
                continue

            frame = slide.shapes.add_textbox(*position).text_frame
            frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
            frame.auto_size = MSO_AUTO_SIZE.NONE
            frame.word_wrap = False
            for index, line in enumerate(element.lines):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                paragraph.line_spacing = Pt(element.line_height * 0.75)
                paragraph.space_before = paragraph.space_after = Pt(0)
                run = paragraph.add_run()
                run.text = line
                font = run.font
                font.name = FONT
                font.bold = element.bold
                font.size = Pt(element.font_size * 0.75)
                font.color.rgb = rgb(element.color)
                east_asian = OxmlElement("a:ea")
                east_asian.set("typeface", FONT)
                run._r.get_or_add_rPr().append(east_asian)
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()
