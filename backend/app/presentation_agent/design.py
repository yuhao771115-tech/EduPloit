import re
from collections.abc import Callable

from app.presentation_agent.models import CURRENT_DESIGN, EditableText, PageRole, PresentationDocument, SlideLayout, document_fields
from app.presentation_agent.render import Element, Slide, rectangle, text


BACKGROUND = "#F6F7FC"
WHITE = "#FFFFFF"
INK = "#101A34"
MUTED = "#52607C"
INDIGO = "#3939B8"
NIGHT = "#22256B"
BLUE = "#5958EA"
LIGHT_BLUE = "#E8EBFF"
LIME = "#DFFD83"
LIGHT_LIME = "#F0F6DD"
RULE = "#D9DEF2"

LEFT = 72
RIGHT = 1208
BODY_TOP = 232
BODY_HEIGHT = 388

Card = tuple[int, int, int, int]
BodyLayout = Callable[[list[EditableText]], list[Element]]


def panel(box: Card, color: str, *, radius: int = 19) -> Element:
    x, y, width, height = box
    return Element(x=x, y=y, width=width, height=height, color=color, radius=radius)


def circle(x: int, y: int, diameter: int, color: str, *, ring: bool = False) -> Element:
    return Element(
        x=x, y=y, width=diameter, height=diameter, shape="ellipse", color=color,
        filled=not ring, stroke=color if ring else None, stroke_width=2 if ring else 0,
    )


def field_text(field: EditableText, box: Card, size: int, color: str, *, bold: bool = False) -> Element:
    return text(field.value, *box, size, color, bold=bold, editable=field)


def cover(document: PresentationDocument, fields: dict[str, EditableText]) -> Slide:
    title = field_text(fields["title"], (LEFT, 168, 622, 306), 69, INK, bold=True)
    content = [
        panel((744, 42, 480, 636), NIGHT, radius=28),
        rectangle(795, 344, 378, 1, "#454796"),
        rectangle(983, 113, 1, 469, "#454796"),
        circle(807, 168, 352, "#5255A8", ring=True),
        circle(831, 192, 304, "#6A69D7", ring=True),
        circle(855, 216, 256, BLUE),
        circle(918, 279, 130, LIME),
        circle(963, 324, 40, NIGHT),
        circle(1098, 220, 41, "#A7B0FF"),
        circle(824, 411, 30, LIME),
        panel((1098, 531, 70, 9), "#949FFF", radius=4),
        panel((1098, 552, 44, 9), "#666AB8", radius=4),
        panel((LEFT, 108, 64, 7), INDIGO, radius=3),
        circle(148, 104, 15, LIME),
        title,
    ]
    if document.outline.subtitle:
        bottom = title.y + len(title.lines or []) * title.line_height
        content.append(field_text(fields["subtitle"], (LEFT, bottom + 19, 590, 106), 28, MUTED))
    content.append(rectangle(LEFT, 643, 605, 2, RULE))
    return Slide(title=document.outline.title, background=BACKGROUND, elements=content)


def agenda(document: PresentationDocument, fields: dict[str, EditableText]) -> Slide:
    count = len(document.outline.sections)
    content = [
        panel((LEFT, 59, 309, 602), NIGHT, radius=24),
        panel((106, 114, 53, 6), LIME, radius=3),
        field_text(fields["agenda"], (106, 171, 241, 155), 55, WHITE, bold=True),
        text(f"{count} 个部分", 108, 347, 218, 34, 24, "#CFD3FC"),
        circle(162, 478, 143, "#595EBD", ring=True),
        circle(185, 501, 97, "#595EBD", ring=True),
        circle(219, 535, 29, LIME),
    ]
    columns = 1 if count == 1 else 2
    rows = (count + columns - 1) // columns
    width = (803 - 18 * (columns - 1)) // columns
    height = min(238, (602 - 18 * (rows - 1)) // rows)
    list_top = 59 + (602 - height * rows - 18 * (rows - 1)) // 2
    for index, section in enumerate(document.outline.sections):
        row, column = divmod(index, columns)
        x, y = 405 + column * (width + 18), list_top + row * (height + 18)
        card_width = 803 if columns == 2 and index == count - 1 and count % 2 else width
        content.extend([
            panel((x, y, card_width, height), WHITE if index % 2 == 0 else LIGHT_BLUE),
            panel((x + 23, y + 24, 52, 34), LIGHT_BLUE if index % 2 == 0 else WHITE, radius=9),
            text(f"{index + 1:02d}", x + 35, y + 27, 34, 28, 19, INDIGO, bold=True),
            field_text(fields[f"section.{index}"], (x + 24, y + 73, card_width - 48, 82), 34, INK, bold=True),
        ])
        if height >= 220:
            content.append(text(f"{len(section.topics)} 个主题", x + 24, y + height - 54, card_width - 48, 31, 21, MUTED))
    return Slide(title=document.agenda_title, background=BACKGROUND, elements=content)


def mosaic(fields: list[EditableText]) -> list[Element]:
    columns = (LEFT, 650)
    if len(fields) == 2:
        boxes = [(x, BODY_TOP, 558, BODY_HEIGHT) for x in columns]
    elif len(fields) == 3:
        boxes = [(LEFT, BODY_TOP, 558, BODY_HEIGHT), (650, BODY_TOP, 558, 184), (650, BODY_TOP + 204, 558, 184)]
    else:
        boxes = [(x, BODY_TOP + index * 204, 558, 184) for index in range(2) for x in columns]
    accents = (BLUE, "#82AA28", "#7875D7", "#4D84D3")
    backgrounds = (WHITE, LIGHT_LIME, LIGHT_BLUE, WHITE)
    content = []
    for field, (x, y, width, height), accent, fill in zip(fields, boxes, accents, backgrounds):
        content.extend([
            panel((x, y, width, height), fill),
            panel((x + 29, y + 23, 33, 5), accent, radius=2),
            field_text(field, (x + 29, y + 43, width - 58, height - 63), 36 if height > 250 else 29, INK),
        ])
    return content


def paired(fields: list[EditableText]) -> list[Element]:
    split = (len(fields) + 1) // 2
    content = []
    for x, items, fill, accent in ((LEFT, fields[:split], LIGHT_BLUE, INDIGO), (650, fields[split:], LIGHT_LIME, "#516B1B")):
        content.extend([
            panel((x, BODY_TOP, 558, BODY_HEIGHT), fill),
            panel((x + 28, BODY_TOP + 24, 47, 6), accent, radius=3),
        ])
        item_height = (BODY_HEIGHT - 70) // len(items)
        for index, field in enumerate(items):
            top = BODY_TOP + 47 + index * item_height
            if index > 0:
                content.append(rectangle(x + 28, top - 9, 500, 1, accent))
            content.append(field_text(field, (x + 28, top, 502, item_height - 16), 34 if len(items) == 1 else 28, INK))
    return content


def process(fields: list[EditableText]) -> list[Element]:
    gap = 38
    count = len(fields)
    width = (RIGHT - LEFT - gap * (count - 1)) // count
    content = []
    for index, field in enumerate(fields):
        x = LEFT + index * (width + gap)
        top = BODY_TOP + 16
        if index > 0:
            content.append(Element(x=x - 31, y=top + 157, width=24, height=20, color=INDIGO, shape="arrow"))
        content.extend([
            panel((x, top, width, 346), WHITE),
            circle(x + 19, top + 23, 47, LIGHT_BLUE if index % 2 == 0 else LIGHT_LIME),
            text(f"{index + 1:02d}", x + 29, top + 34, 34, 28, 18, INDIGO, bold=True),
            field_text(field, (x + 20, top + 87, width - 40, 235), 31 if count < 4 else 28, INK),
        ])
    return content


def highlight(fields: list[EditableText]) -> list[Element]:
    width = 531
    content = [
        panel((LEFT, BODY_TOP, width, BODY_HEIGHT), NIGHT, radius=23),
        panel((LEFT + 28, BODY_TOP + 33, 58, 6), LIME, radius=3),
        field_text(fields[0], (LEFT + 28, BODY_TOP + 67, width - 56, BODY_HEIGHT - 98), 39, WHITE, bold=True),
    ]
    height = (BODY_HEIGHT - 11 * (len(fields) - 2)) // (len(fields) - 1)
    for index, field in enumerate(fields[1:]):
        y = BODY_TOP + index * (height + 11)
        content.extend([
            panel((623, y, 585, height), (LIGHT_BLUE, WHITE, LIGHT_LIME)[index]),
            circle(644, y + 19, 12, BLUE),
            field_text(field, (671, y + 15, 512, height - 29), 29, INK),
        ])
    return content


def rows(fields: list[EditableText], *, ordered: bool) -> list[Element]:
    height = (BODY_HEIGHT + 18 - 7 * (len(fields) - 1)) // len(fields)
    content = []
    for index, field in enumerate(fields):
        y = BODY_TOP - 8 + index * (height + 7)
        content.append(panel((LEFT, y, RIGHT - LEFT, height), (WHITE, LIGHT_BLUE)[index % 2], radius=12))
        if ordered:
            content.extend([
                circle(LEFT + 12, y + 12, 27, LIGHT_LIME),
                text(str(index + 1), LEFT + 21, y + 16, 17, 22, 14, INDIGO, bold=True),
            ])
        else:
            content.append(panel((LEFT + 12, y + 14, 5, height - 28), BLUE, radius=2))
        content.append(field_text(field, (LEFT + 48, y + 6, RIGHT - LEFT - 63, height - 12), 27, INK))
    return content


LAYOUTS: dict[SlideLayout, BodyLayout] = {
    "mosaic": mosaic, "paired": paired, "process": process, "highlight": highlight,
}


def choose_layout(title: str, index: int) -> SlideLayout:
    if re.search(r"对比|比较|差异|区别|优缺点|权衡|\b(vs|comparison|compare|trade.off)\b", title, re.I):
        return "paired"
    if re.search(r"步骤|流程|实施过程|遍历过程|工作原理|\b(workflow|process|steps|pipeline)\b", title, re.I):
        return "process"
    if re.search(r"总结|小结|结论|回顾|展望|关键要点|\b(summary|recap|takeaways|conclusion)\b", title, re.I):
        return "highlight"
    fallback: tuple[SlideLayout, ...] = ("mosaic", "highlight", "paired")
    return fallback[index % len(fallback)]


def apply_design(document: PresentationDocument) -> PresentationDocument:
    topics = [topic for section in document.outline.sections for topic in section.topics]
    layouts = document.page_layouts or [choose_layout(topic, index) for index, topic in enumerate(topics)]
    roles: list[PageRole] = document.page_roles or [
        "emphasis" if re.fullmatch(r"章节导入|章节概览|结语|致谢|答疑|Q\s*&\s*A", topic, re.I) else "content"
        for topic in topics
    ]
    return document.model_copy(update={"design_version": CURRENT_DESIGN, "page_layouts": layouts, "page_roles": roles})


def build_designed_slides(document: PresentationDocument) -> list[Slide]:
    fields = document_fields(document)
    slides = [cover(document, fields), agenda(document, fields)]
    total = len(document.points) + 2
    for section_index, section in enumerate(document.outline.sections):
        for topic_index, title in enumerate(section.topics):
            ordinal = len(slides) + 1
            index = ordinal - 3
            section_field = fields[f"section.{section_index}"]
            title_field = fields[f"topic.{section_index}.{topic_index}"]
            points = [fields[f"point.{index}.{point}"] for point in range(len(document.points[index]))]
            layout = document.page_layouts[index] if document.page_layouts is not None else choose_layout(title, index)
            content = LAYOUTS[layout](points)
            if any(element.editable and element.font_size < 19 for element in content):
                content = rows(points, ordered=layout == "process")
            elements = [
                panel((LEFT, 45, 9, 45), BLUE, radius=4),
                text(f"{section_index + 1:02d}  /  {section_field.value}", LEFT + 25, 47, 1100, 40, 22, INDIGO,
                     editable=section_field, bold=True),
                field_text(title_field, (LEFT, 106, RIGHT - LEFT, 109), 52, INK, bold=True),
                *content,
                panel((LEFT, 663, 980, 4), RULE, radius=2),
                panel((LEFT, 663, round(980 * ordinal / total), 4), BLUE, radius=2),
                text(f"{ordinal:02d} / {total:02d}", 1090, 649, 110, 29, 17, MUTED),
            ]
            slides.append(Slide(title=title, background=BACKGROUND, elements=elements))
    return slides
