from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import StringConstraints, model_validator

from app.profile_demo.models import Shape


MediaKind = Literal["image", "video"]
Ratio = Literal["1:1", "16:9", "9:16"]
MediaStatus = Literal["submitting", "queued", "running", "succeeded", "failed"]
IMAGE_LIMIT = 2100
VIDEO_LIMIT = 1500


class GenerateMedia(Shape):
    kind: MediaKind
    request_id: UUID
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=IMAGE_LIMIT, pattern=r"^[^\x00]+$")]
    ratio: Ratio
    duration: Literal[5, 10] | None = None

    @model_validator(mode="after")
    def validate_kind(self) -> "GenerateMedia":
        if self.kind == "image" and self.duration is not None:
            raise ValueError("图片无需设置时长。")
        if self.kind == "video" and (self.duration is None or len(self.prompt) > VIDEO_LIMIT):
            raise ValueError("请为视频选择 5 秒或 10 秒，描述最多 1500 字。")
        return self


class MediaJobView(Shape):
    id: UUID
    kind: MediaKind
    prompt: str
    ratio: Ratio
    duration: int | None
    status: MediaStatus
    error: str | None
    created_at: datetime
    updated_at: datetime


class MediaJob(MediaJobView):
    user_id: UUID
    request_id: UUID
    provider_task_id: str | None
    next_poll_at: datetime
    history_deleted_at: datetime | None = None
