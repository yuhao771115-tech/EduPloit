from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app.lesson_video import store
from app.lesson_video.models import CreateLesson, LessonView, Presenter
from app.lesson_video.render import video_path
from app.lesson_video.voice import ASSETS, VOICES
from app.profile_demo.accounts import Account, require_account


router = APIRouter(prefix="/api/profile-demo/lesson-videos", tags=["lesson-videos"])
SignedInAccount = Annotated[Account, Depends(require_account)]


@router.get("/presenters/{presenter}/{asset}")
def presenter_asset(presenter: Presenter, asset: Literal["image", "sample"], account: SignedInAccount) -> FileResponse:
    voice = VOICES[presenter]
    if asset == "image":
        path, mime = ASSETS / f"{voice.file}.png", "image/png"
    else:
        path, mime = ASSETS / f"{voice.file}.mp3", "audio/mpeg"
    if not path.is_file():
        raise HTTPException(404, "助教素材暂不可用。")
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/jobs", response_model=list[LessonView])
def jobs(account: SignedInAccount):
    return store.list_jobs(account.id)


@router.post("/jobs", status_code=202, response_model=LessonView)
def create_job(request: CreateLesson, account: SignedInAccount):
    return store.reserve(account.id, request)


@router.get("/jobs/{job_id}", response_model=LessonView)
def job_status(job_id: UUID, account: SignedInAccount):
    return store.get_job(account.id, job_id)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: UUID, account: SignedInAccount) -> None:
    store.delete_job(account.id, job_id)


@router.get("/jobs/{job_id}/file")
def job_file(job_id: UUID, account: SignedInAccount, download: bool = False) -> FileResponse:
    job = store.get_job(account.id, job_id, allow_course_video=True)
    path = video_path(job_id)
    if job.status != "succeeded" or not path.is_file():
        raise HTTPException(404, "讲解视频尚不可播放。")
    return FileResponse(
        path, media_type="video/mp4", filename=f"eduploit-lesson-{str(job_id)[:8]}.mp4",
        content_disposition_type="attachment" if download else "inline",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
