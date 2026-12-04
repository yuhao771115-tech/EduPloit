from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.profile_demo.models import Shape


Presenter = Literal["male", "female", "dafeiyu"]
Status = Literal["queued", "planning", "voicing", "rendering", "succeeded", "failed"]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\r\n]+$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30, pattern=r"^[^\r\n]+$")]
CodeLine = Annotated[str, StringConstraints(max_length=74, pattern=r"^[^\r\n\t]*$")]


class LessonScene(Shape):
    title: Title
    visual: Literal["concept", "steps", "code", "bfs"]
    narration: list[Line] = Field(min_length=1, max_length=2)
    points: list[Line] = Field(default_factory=list, max_length=4)
    code: list[CodeLine] = Field(default_factory=list, max_length=9)
    highlights: list[Annotated[int, Field(ge=1, le=9)]] = Field(default_factory=list, max_length=3)
    bfs_step: Annotated[int, Field(ge=0, le=3)] | None = None

    @model_validator(mode="after")
    def check_visual(self) -> "LessonScene":
        if self.visual == "bfs" and self.bfs_step is None:
            raise ValueError("BFS 画面需要有效的演示步骤。")
        if self.visual != "bfs" and self.bfs_step is not None:
            raise ValueError("只有 BFS 画面可指定 BFS 步骤。")
        if self.visual == "code" and (not self.code or any(line > len(self.code) for line in self.highlights)):
            raise ValueError("代码画面需要有效代码和对应的高亮行。")
        if self.visual != "code" and (self.code or self.highlights):
            raise ValueError("只有代码画面可以提供代码和高亮行。")
        if self.visual in {"concept", "steps"} and not self.points:
            raise ValueError("概念和步骤画面需要至少一个要点。")
        return self


class LessonPlan(Shape):
    title: Title
    scenes: list[LessonScene] = Field(min_length=4, max_length=7)

    @model_validator(mode="after")
    def check_bfs_order(self) -> "LessonPlan":
        steps = [scene.bfs_step for scene in self.scenes if scene.bfs_step is not None]
        if steps and steps != [0, 1, 2, 3]:
            raise ValueError("BFS 演示需要按 0、1、2、3 的顺序各出现一次。")
        return self


class CreateLesson(Shape):
    request_id: UUID
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
    presenter: Presenter


class LessonView(Shape):
    id: UUID
    prompt: str
    presenter: Presenter
    status: Status
    plan: LessonPlan | None
    error: str | None
    duration_seconds: float | None
    created_at: datetime
    updated_at: datetime


class LessonJob(LessonView):
    user_id: UUID
    request_id: UUID
    lease_until: datetime | None
    attempts: int
    history_deleted_at: datetime | None = None
