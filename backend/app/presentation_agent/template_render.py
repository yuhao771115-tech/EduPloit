import math
from typing import Literal

from app.presentation_agent.models import EditableText, PresentationDocument, document_fields
from app.presentation_agent.render import ChartVisual, Element, Slide, rectangle, text, wrap_lines
from app.presentation_agent.template_types import ChartData, TemplateStyle


Box = tuple[int, int, int, int]
LEFT, RIGHT = 88, 1192
Ordinal = Literal["left", "center", "right"]


def label(
    theme: TemplateStyle, value: str | EditableText, box: Box, size: int, *,
    heading: bool = False, color: str | None = None, align: Ordinal = "left",
) -> Element:
    field = value if isinstance(value, EditableText) else None
    return text(
        field.value if field else value, *box, size, color or theme.foreground,
        bold=heading, editable=field, font=theme.heading_font if heading else theme.body_font, align=align,
    )


def title_size(value: str, width: int, preferred: int, minimum: int) -> int:
    return next(
        (size for size in range(preferred, minimum - 1, -1) if len(wrap_lines(value, size, width)) == 1),
        preferred,
    )


def cover(theme: TemplateStyle, fields: dict[str, EditableText]) -> Slide:
    split = theme.cover_layout == "split"
    stacked = theme.cover_layout == "stacked"
    background = Element(
        x=744 if split else 0, y=0, width=536 if split else 1280, height=720,
        color=theme.cover_background, asset=theme.cover_asset,
    )
    width = 609 if split else 510
    size = title_size(fields["title"].value, width, 99 if stacked else 83, 52)
    title = label(theme, fields["title"], (LEFT, 176 if stacked else 208, width, 242),
                  size, heading=True, color=theme.cover_foreground)
    elements = [background]
    if split:
        elements.append(rectangle(740, 0, 4, 720, theme.cover_accent))
    elements.extend([
        rectangle(LEFT, 119, 100, 4, theme.cover_accent),
        title,
    ])
    if fields["subtitle"].value:
        bottom = title.y + len(title.lines or []) * title.line_height
        elements.append(label(
            theme, fields["subtitle"], (LEFT, bottom + 24, 520, 140), 32, color=theme.cover_foreground,
        ))
    return Slide(title=fields["title"].value, background=theme.cover_background, elements=elements)


def ordinal(theme: TemplateStyle, number: int) -> str:
    if theme.body_layout == "sewn" and 1 <= number <= 6:
        return "一二三四五六"[number - 1]
    return f"{number:02d}"


def agenda(theme: TemplateStyle, document: PresentationDocument, fields: dict[str, EditableText]) -> Slide:
    layout = theme.agenda_layout
    editorial = layout == "editorial"
    rows = layout in {"editorial", "rows"}
    centered = layout == "centered"
    stairs = layout == "stairs"
    title = label(theme, fields["agenda"], (LEFT, 78, 375 if editorial else RIGHT - LEFT, 105), 72,
                  heading=True, align="center" if centered else "left")
    elements = [
        *([rectangle(0, 0, 1280, 211, theme.emphasis_accent)] if stairs else []),
        title,
    ]
    count = len(document.outline.sections)
    if rows:
        x = 454 if editorial else LEFT
        row_height = min(124, 460 // count)
        top = 113 if editorial else 200
        for index in range(count):
            y = top + row_height * index
            elements.extend([
                rectangle(x, y, RIGHT - x, 1, theme.divider),
                label(theme, ordinal(theme, index + 1), (x, y + 12, 104, row_height - 18),
                      38, color=theme.accent),
                label(theme, fields[f"section.{index}"], (x + 116, y + 12, RIGHT - x - 116, row_height - 18),
                      38, heading=True),
            ])
        elements.append(rectangle(x, top + count * row_height, RIGHT - x, 1, theme.divider))
    else:
        elements.append(rectangle(LEFT, 222, RIGHT - LEFT, 2 if not centered else 1, theme.divider))
        columns = min(count, 3)
        step = (RIGHT - LEFT) // columns
        for index in range(count):
            row, column = divmod(index, columns)
            x = LEFT + column * step
            y = 250 + row * 196 + (column * 28 if stairs and count <= 3 else 0)
            align = "center" if centered else "left"
            width = step - 24
            elements.extend([
                label(theme, ordinal(theme, index + 1), (x, y, width, 66), 45,
                      color=theme.accent, align=align),
                rectangle(x, y + 74, width, 2 if stairs else 1, theme.divider),
                label(theme, fields[f"section.{index}"], (x, y + 88, width, 96), 36,
                      heading=True, align=align),
            ])
    return Slide(title=document.agenda_title, background=theme.background, elements=elements)


def page_header(theme: TemplateStyle, title: EditableText, section: EditableText) -> list[Element]:
    centered = theme.body_layout == "sewn"
    align = "center" if centered else "left"
    return [
        label(theme, section, (LEFT, 62, RIGHT - LEFT, 37), 23, color=theme.accent, align=align),
        label(theme, title, (LEFT, 112, RIGHT - LEFT, 114), 58, heading=True, align=align),
        rectangle(LEFT, 231, RIGHT - LEFT, 1, theme.divider),
    ]


def rows(theme: TemplateStyle, items: list[EditableText], x: int, y: int, width: int, height: int) -> list[Element]:
    elements = []
    row_height = height // len(items)
    for index, item in enumerate(items):
        top = y + index * row_height
        elements.extend([
            rectangle(x, top + row_height - 3, width, 1, theme.divider),
            label(theme, ordinal(theme, index + 1), (x, top + 15, 62, 43), 26, color=theme.accent),
            label(theme, item, (x + 79, top + 12, width - 79, row_height - 25), 33),
        ])
    return elements


def side_page(theme: TemplateStyle, title: EditableText, section: EditableText, items: list[EditableText]) -> list[Element]:
    dark = theme.body_layout == "split"
    split = 420 if dark else 386
    size = title_size(title.value, split - LEFT - 27, 61, 36)
    accent = theme.emphasis_accent if dark else theme.accent
    foreground = theme.emphasis_foreground if dark else theme.foreground
    return [
        rectangle(0 if dark else split, 0 if dark else 106,
                  split if dark else 1, 720 if dark else 509, theme.emphasis_background if dark else theme.divider),
        rectangle(LEFT, 115, 72, 3, accent),
        label(theme, section, (LEFT, 144, split - LEFT - 27, 79), 25, color=accent),
        label(theme, title, (LEFT, 249, split - LEFT - 27, 292), size, heading=True, color=foreground),
        *rows(theme, items, split + 50, 122, RIGHT - split - 50, 493),
    ]


def columns(
    theme: TemplateStyle, items: list[EditableText], *, pairing: bool = False, ordered: bool = False,
) -> list[Element]:
    creative = theme.body_layout == "band"
    dense = len(items) == 4 or any(len(item.value) > 98 for item in items)
    count = 2 if dense or pairing else len(items)
    step = (RIGHT - LEFT + 28) // count
    elements = [rectangle(0, 300, 1280, 283, theme.panel)] if creative else []
    if pairing:
        columns = [items[:(len(items) + 1) // 2], items[(len(items) + 1) // 2:]]
        return elements + [
            element
            for index, group in enumerate(columns)
            for element in rows(theme, group, LEFT + index * step, 268, step - 28, 354)
        ]
    for index, item in enumerate(items):
        row, column = divmod(index, count)
        x = LEFT + column * step
        y = 270 + row * 178
        width = step - 28
        elements.append(rectangle(x, y, width, 2, theme.accent if creative else theme.divider))
        content_y = y + 20
        if ordered or creative:
            elements.append(label(theme, ordinal(theme, index + 1), (x, y + 12, width, 49),
                                  37, color=theme.accent))
            content_y = y + 64
        body = label(theme, item, (x, content_y, width, 622 - content_y if not dense else y + 168 - content_y),
                     31 if not dense else 26)
        if (len(body.lines or []) * body.line_height > body.height
                or body.font_size < 17):
            return rows(theme, items, LEFT, 260, RIGHT - LEFT, 368)
        elements.append(body)
    return elements


def chart_visual(theme: TemplateStyle, chart: ChartData) -> ChartVisual:
    low, high = min(0, *chart.values), max(0, *chart.values)
    raw = (high - low) / 4 or 1
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(factor * magnitude for factor in (1, 2, 5, 10) if raw <= factor * magnitude)
    minimum, maximum = math.floor(low / step) * step, math.ceil(high / step) * step
    if low < 0 and low - minimum < step * 0.25:
        minimum -= step
    if maximum - high < step * 0.25:
        maximum += step
    return ChartVisual(
        data=chart, kind=theme.chart_type, minimum=minimum, maximum=maximum,
        major_unit=step, grid_color=theme.divider, text_color=theme.foreground,
    )


def chart_page(theme: TemplateStyle, chart: ChartData, items: list[EditableText]) -> list[Element]:
    chart_left = 624 if len(items) == 4 and any(len(item.value) > 140 for item in items) else 548
    result = [
        Element(x=chart_left, y=258, width=RIGHT - chart_left, height=374, color=theme.accent, font=theme.body_font,
                chart=chart_visual(theme, chart)),
    ]
    for index, item in enumerate(items):
        y = 264 + index * (382 // len(items))
        height = 382 // len(items)
        result.extend([
            rectangle(LEFT, y + 4, 3, height - 14, theme.divider),
            label(theme, item, (LEFT + 18, y, chart_left - LEFT - 40, height - 4), 25),
        ])
    return result


def emphasis_page(
    theme: TemplateStyle, title: EditableText, section: EditableText, items: list[EditableText],
) -> list[Element]:
    centered = theme.body_layout in {"band", "sewn"}
    align = "center" if centered else "left"
    return [
        rectangle(LEFT, 115, RIGHT - LEFT, 2, theme.emphasis_accent),
        label(theme, section, (LEFT, 143, RIGHT - LEFT, 49), 24, color=theme.emphasis_accent, align=align),
        label(theme, title, (LEFT, 210, RIGHT - LEFT, 155), 92, heading=True, color=theme.emphasis_foreground, align=align),
        *[
            label(theme, item, (LEFT, 390 + (237 // len(items)) * index, RIGHT - LEFT, 232 // len(items)),
                  30, color=theme.emphasis_foreground, align=align)
            for index, item in enumerate(items)
        ],
    ]


def build_template_slides(document: PresentationDocument, theme: TemplateStyle) -> list[Slide]:
    fields = document_fields(document)
    slides = [cover(theme, fields), agenda(theme, document, fields)]
    for section_index, section in enumerate(document.outline.sections):
        section_field = fields[f"section.{section_index}"]
        for index in range(len(section.topics)):
            page = len(slides) + 1
            point_index = page - 3
            title = fields[f"topic.{section_index}.{index}"]
            items = [fields[f"point.{point_index}.{i}"] for i in range(len(document.points[point_index]))]
            layout = document.page_layouts[point_index] if document.page_layouts else "mosaic"
            background, footer = theme.background, theme.muted
            if selected_chart := document.charts.get(page):
                elements = page_header(theme, title, section_field) + chart_page(theme, selected_chart, items)
            elif document.page_roles and document.page_roles[point_index] == "emphasis":
                elements = emphasis_page(theme, title, section_field, items)
                background, footer = theme.emphasis_background, theme.emphasis_foreground
            elif theme.body_layout in {"split", "sewn"} and layout != "paired":
                elements = side_page(theme, title, section_field, items)
            else:
                elements = page_header(theme, title, section_field)
                if theme.body_layout in {"rail", "band"} or layout in {"paired", "process"}:
                    elements.extend(columns(theme, items, pairing=layout == "paired", ordered=layout == "process"))
                else:
                    elements.extend(rows(theme, items, LEFT, 254, RIGHT - LEFT, 377))
            elements.append(label(theme, f"{page:02d}", (1120, 658, 72, 30), 17, color=footer, align="right"))
            slides.append(Slide(title=title.value, background=background, elements=elements))
    return slides
