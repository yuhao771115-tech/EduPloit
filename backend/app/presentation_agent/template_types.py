from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.profile_demo.models import Shape


TemplateId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
AssetId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}\.(png|jpg)$")]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
ChartLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
ChartNumber = Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]
SlideFont = Literal["Microsoft YaHei", "KaiTi", "SimSun"]


class TemplateSummary(Shape):
    slug: TemplateId
    name: str
    version: int = Field(ge=1)
    tagline: str


class TemplateStyle(TemplateSummary):
    cover_asset: AssetId
    cover_layout: Literal["split", "image", "stacked"]
    agenda_layout: Literal["editorial", "rows", "columns", "stairs", "centered"]
    body_layout: Literal["editorial", "rail", "split", "band", "sewn"]
    chart_type: Literal["column", "line"]
    background: Color
    foreground: Color
    muted: Color
    accent: Color
    divider: Color
    panel: Color
    cover_background: Color
    cover_foreground: Color
    cover_accent: Color
    emphasis_background: Color
    emphasis_foreground: Color
    emphasis_accent: Color
    heading_font: SlideFont = "Microsoft YaHei"
    body_font: SlideFont = "Microsoft YaHei"


class TemplateOption(TemplateSummary):
    cover_asset: AssetId
    cover_layout: Literal["split", "image", "stacked"]
    cover_background: Color
    cover_foreground: Color
    cover_accent: Color
    heading_font: SlideFont


class ChartData(Shape):
    labels: list[ChartLabel] = Field(min_length=2, max_length=8)
    values: list[ChartNumber] = Field(min_length=2, max_length=8)
    unit: Literal["", "%"] = ""

    @model_validator(mode="after")
    def check_series(self) -> "ChartData":
        if len(self.labels) != len(self.values) or len(set(self.labels)) != len(self.labels):
            raise ValueError("图表的标签必须唯一，并和数值逐一对应。")
        return self
