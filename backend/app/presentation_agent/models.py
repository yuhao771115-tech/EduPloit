from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BeforeValidator, Field, StringConstraints, model_validator

from app.presentation_agent.template_types import ChartData, TemplateId, TemplateStyle
from app.profile_demo.models import Shape


MAX_CONTENT_SLIDES = 18
PAGES_PER_BATCH = 4
MAX_POINT_LENGTH = 220
MAX_TITLE_LENGTH = 60
MAX_SUBTITLE_LENGTH = 90
MAX_SECTION_LENGTH = 36
CURRENT_DESIGN = 2
DeckTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_LENGTH, pattern=r"^[^\r\n]+$")]
SectionTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SECTION_LENGTH, pattern=r"^[^\r\n]+$")]
Subtitle = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_SUBTITLE_LENGTH, pattern=r"^[^\r\n]*$")]
ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
EditValue = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_POINT_LENGTH, pattern=r"^[^\r\n\x00]*$")]
FieldKey = Annotated[str, StringConstraints(pattern=r"^(?:title|subtitle|agenda|section\.\d|topic\.\d\.\d|point\.\d{1,2}\.\d)$")]
VersionOrigin = Literal["generated", "manual", "ai"]
SlideLayout = Literal["mosaic", "paired", "process", "highlight"]
PageRole = Literal["content", "emphasis"]


def fit_slide_point(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = " ".join(value.split())
    if len(text) <= MAX_POINT_LENGTH:
        return text
    sentence_end = max(text.rfind(mark, 0, MAX_POINT_LENGTH) for mark in ("。", "！", "？", "；", ". ", "! ", "? ", "; "))
    if sentence_end >= MAX_POINT_LENGTH // 2:
        return text[:sentence_end + 1]
    return text[:MAX_POINT_LENGTH - 1].rstrip() + "…"


SlidePoint = Annotated[str, StringConstraints(min_length=1, max_length=MAX_POINT_LENGTH), BeforeValidator(fit_slide_point)]


class Section(Shape):
    title: SectionTitle
    topics: list[SectionTitle] = Field(min_length=1, max_length=6)


class Outline(Shape):
    title: DeckTitle
    subtitle: Subtitle = ""
    sections: list[Section] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def check_slide_count(self) -> "Outline":
        if sum(len(section.topics) for section in self.sections) > MAX_CONTENT_SLIDES:
            raise ValueError("大纲最多包含 18 个小标题。")
        return self


class Message(Shape):
    role: Literal["user", "assistant"]
    content: ChatText


class OutlineRequest(Shape):
    message: ChatText
    history: list[Message] = Field(default_factory=list, max_length=12)
    outline: Outline | None = None


class OutlineReply(Shape):
    message: ChatText
    outline: Outline | None


class GenerationRequest(Shape):
    confirmed_outline: Outline
    history: list[Message] = Field(default_factory=list, max_length=12)
    template_id: TemplateId | None = None


class PageCopy(Shape):
    page: int = Field(ge=1, le=MAX_CONTENT_SLIDES)
    points: list[SlidePoint] = Field(min_length=2, max_length=4)


class DeckCopy(Shape):
    pages: list[PageCopy] = Field(min_length=1, max_length=PAGES_PER_BATCH)


class PresentationDocument(Shape):
    outline: Outline
    agenda_title: SectionTitle = "目录"
    points: list[Annotated[list[SlidePoint], Field(min_length=2, max_length=4)]]
    design_version: Literal[1, 2] = 1
    page_layouts: list[SlideLayout] | None = None
    page_roles: list[PageRole] | None = None
    template: TemplateStyle | None = None
    charts: dict[int, ChartData] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_content_pages(self) -> "PresentationDocument":
        if len(self.points) != sum(len(section.topics) for section in self.outline.sections):
            raise ValueError("正文页数必须与大纲一致。")
        if self.page_layouts is not None and len(self.page_layouts) != len(self.points):
            raise ValueError("每张正文页必须有对应的版式。")
        if self.page_roles is not None and len(self.page_roles) != len(self.points):
            raise ValueError("每张正文页必须有对应的页面用途。")
        if any(not 3 <= page <= len(self.points) + 2 for page in self.charts):
            raise ValueError("图表必须关联到已有的正文页。")
        return self


class EditableText(Shape):
    key: FieldKey
    page: int
    label: str
    value: str
    max_length: int
    optional: bool = False


def document_fields(document: PresentationDocument) -> dict[str, EditableText]:
    outline = document.outline
    fields = [
        EditableText(key="title", page=1, label="封面标题", value=outline.title, max_length=MAX_TITLE_LENGTH),
        EditableText(key="subtitle", page=1, label="封面副标题", value=outline.subtitle, max_length=MAX_SUBTITLE_LENGTH, optional=True),
        EditableText(key="agenda", page=2, label="目录标题", value=document.agenda_title, max_length=MAX_SECTION_LENGTH),
    ]
    page = 0
    for section_index, section in enumerate(outline.sections):
        fields.append(EditableText(key=f"section.{section_index}", page=2, label=f"第 {section_index + 1} 部分标题",
                                   value=section.title, max_length=MAX_SECTION_LENGTH))
        for topic_index, topic in enumerate(section.topics):
            fields.append(EditableText(key=f"topic.{section_index}.{topic_index}", page=page + 3,
                                       label="正文页标题", value=topic, max_length=MAX_SECTION_LENGTH))
            fields.extend(EditableText(key=f"point.{page}.{point_index}", page=page + 3,
                                       label=f"第 {point_index + 1} 条要点", value=point, max_length=MAX_POINT_LENGTH)
                          for point_index, point in enumerate(document.points[page]))
            page += 1
    return {field.key: field for field in fields}


class TextChange(Shape):
    field: FieldKey
    value: EditValue


def apply_text_changes(document: PresentationDocument, changes: list[TextChange]) -> PresentationDocument:
    fields = document_fields(document)
    updated = document.model_dump()
    outline = updated["outline"]
    for change in changes:
        field = fields.get(change.field)
        if field is None:
            raise ValueError("找不到要修改的文字。")
        if len(change.value) > field.max_length or (not change.value and not field.optional):
            raise ValueError(f"{field.label}必须填写有效文字，最多 {field.max_length} 字。")
        category, *index = change.field.split(".")
        if category in {"title", "subtitle"}:
            outline[category] = change.value
        elif category == "agenda":
            updated["agenda_title"] = change.value
        elif category == "section":
            outline["sections"][int(index[0])]["title"] = change.value
        elif category == "topic":
            outline["sections"][int(index[0])]["topics"][int(index[1])] = change.value
        else:
            updated["points"][int(index[0])][int(index[1])] = change.value
    return PresentationDocument.model_validate(updated)


class RevisionedRequest(Shape):
    revision: int = Field(ge=0)


class SaveOutline(RevisionedRequest):
    outline: Outline


class ConfirmOutline(RevisionedRequest):
    confirmed_outline: Outline
    template_id: TemplateId


class ApplyTemplate(RevisionedRequest):
    template_id: TemplateId | None = None


class WorkspaceMessage(RevisionedRequest):
    message: ChatText
    mode: Literal["outline", "revise"]
    outline: Outline | None = None
    page: int | None = Field(default=None, ge=1, le=MAX_CONTENT_SLIDES + 2)


class EditSlideText(RevisionedRequest, TextChange):
    pass


class SavedMessage(Message):
    version: int | None = None


class VersionSummary(Shape):
    id: UUID
    version: int
    origin: VersionOrigin
    created_at: datetime


class ThreadSummary(Shape):
    id: UUID
    title: str
    updated_at: datetime
    latest_version: int | None
