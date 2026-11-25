from io import BytesIO
import re
from typing import Literal
from unicodedata import east_asian_width

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_DATA_LABEL_POSITION, XL_MARKER_STYLE, XL_TICK_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Pt
from pydantic import BaseModel

from app.presentation_agent.models import EditableText, Outline, PresentationDocument, document_fields
from app.presentation_agent.template_library import cover_path
from app.presentation_agent.template_types import AssetId, ChartData, SlideFont


SLIDE_WIDTH = 1280
SLIDE_HEIGHT = 720
NAVY = "#142748"
INK = "#203450"
MUTED = "#48617C"
TEAL = "#087C74"
RULE = "#D4E1EC"
PAPER = "#FFFFFF"
WORD = re.compile(r"[A-Za-z0-9]+(?:[-._'][A-Za-z0-9]+)*|\s+|.")
CLOSING_MARKS = "，。！？、；：）】》」』…,.!?;:)]}"


class ChartVisual(BaseModel):
    data: ChartData
    kind: Literal["column", "line"]
    minimum: float
    maximum: float
    major_unit: float
    grid_color: str
    text_color: str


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
    shape: Literal["rectangle", "ellipse", "arrow"] = "rectangle"
    radius: int = 0
    stroke: str | None = None
    stroke_width: int = 0
    filled: bool = True
    font: SlideFont = "Microsoft YaHei"
    align: Literal["left", "center", "right"] = "left"
    asset: AssetId | None = None
    chart: ChartVisual | None = None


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
    font: SlideFont = "Microsoft YaHei", align: Literal["left", "center", "right"] = "left",
) -> Element:
    while True:
        lines = wrap_lines(value, font_size, width)
        line_height = round(font_size * 1.24)
        if len(lines) * line_height <= height or font_size <= 12:
            break
        font_size -= 1
    return Element(x=x, y=y, width=width, height=height, color=color, lines=lines,
                   font_size=font_size, line_height=line_height, bold=bold, editable=editable, font=font, align=align)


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


def add_shape(slide, element: Element, position: tuple) -> None:
    if element.shape == "ellipse":
        shape_type = MSO_SHAPE.OVAL
    elif element.shape == "arrow":
        shape_type = MSO_SHAPE.RIGHT_ARROW
    else:
        shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if element.radius else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(shape_type, *position)
    if element.radius:
        shape.adjustments[0] = element.radius / min(element.width, element.height)
    if element.shape == "arrow":
        shape.adjustments[0] = 0.36
        shape.adjustments[1] = 0.48

    if element.filled:
        shape.fill.solid()
        shape.fill.fore_color.rgb = rgb(element.color)
    else:
        shape.fill.background()
    if element.stroke:
        shape.line.color.rgb = rgb(element.stroke)
        shape.line.width = Pt(element.stroke_width * 0.75)
    else:
        shape.line.fill.background()
    shape._element.spPr.append(OxmlElement("a:effectLst"))


def add_chart(slide, element: Element, position: tuple, background: str) -> None:
    visual = element.chart
    data = visual.data
    divisor = 100 if data.unit == "%" else 1
    if data.unit == "%":
        precision = max(len(f"{value:.6f}".rstrip("0").partition(".")[2]) for value in data.values)
        number_format = ("0." + "0" * precision if precision else "0") + "%"
    else:
        number_format = "General"
    source = CategoryChartData(number_format=number_format)
    source.categories = data.labels
    source.add_series("数值", [value / divisor for value in data.values])
    kind = XL_CHART_TYPE.LINE_MARKERS if visual.kind == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED
    chart = slide.shapes.add_chart(kind, *position, source).chart
    chart.has_title = chart.has_legend = False
    chart.font.name = element.font
    chart.font.color.rgb = rgb(visual.text_color)
    chart.font.size = Pt(12)

    fill = OxmlElement("c:spPr")
    solid = OxmlElement("a:solidFill")
    color = OxmlElement("a:srgbClr")
    color.set("val", background.removeprefix("#"))
    solid.append(color)
    fill.append(solid)
    chart.element.insert_element_before(fill, "c:txPr", "c:externalData")

    chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
    axis = chart.value_axis
    axis.minimum_scale = visual.minimum / divisor
    axis.maximum_scale = visual.maximum / divisor
    axis.major_unit = visual.major_unit / divisor
    axis.tick_labels.number_format = number_format
    axis.tick_labels.number_format_is_linked = False
    axis.has_major_gridlines = True
    axis.major_gridlines.format.line.color.rgb = rgb(visual.grid_color)
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_value = True
    plot.data_labels.number_format = number_format
    plot.data_labels.number_format_is_linked = False
    plot.data_labels.position = XL_DATA_LABEL_POSITION.ABOVE if visual.kind == "line" else XL_DATA_LABEL_POSITION.OUTSIDE_END
    plot.data_labels.font.color.rgb = rgb(visual.text_color)
    plot.data_labels.font.size = Pt(12)
    series = chart.series[0]
    if visual.kind == "line":
        series.smooth = False
        series.format.line.color.rgb = rgb(element.color)
        series.format.line.width = Pt(2.25)
        series.marker.style = XL_MARKER_STYLE.CIRCLE
        series.marker.size = 6
        series.marker.format.fill.solid()
        series.marker.format.fill.fore_color.rgb = rgb(element.color)
    else:
        plot.gap_width = 80
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = rgb(element.color)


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
            if element.asset:
                slide.shapes.add_picture(str(cover_path(element.asset)), *position)
                continue
            if element.chart:
                add_chart(slide, element, position, page.background)
                continue
            if element.lines is None:
                add_shape(slide, element, position)
                continue

            frame = slide.shapes.add_textbox(*position).text_frame
            frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
            frame.auto_size = MSO_AUTO_SIZE.NONE
            frame.word_wrap = False
            for index, line in enumerate(element.lines):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                paragraph.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}[element.align]
                paragraph.line_spacing = Pt(element.line_height * 0.75)
                paragraph.space_before = paragraph.space_after = Pt(0)
                run = paragraph.add_run()
                run.text = line
                font = run.font
                font.name = element.font
                font.bold = element.bold
                font.size = Pt(element.font_size * 0.75)
                font.color.rgb = rgb(element.color)
                east_asian = OxmlElement("a:ea")
                east_asian.set("typeface", element.font)
                run._r.get_or_add_rPr().append(east_asian)
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()
