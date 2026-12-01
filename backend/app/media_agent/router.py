from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.media_agent import provider, store
from app.media_agent.models import GenerateMedia, MediaJobView, MediaKind
from app.profile_demo.accounts import Account, require_account


router = APIRouter(prefix="/api/profile-demo/media", tags=["media-generation"])
SignedInAccount = Annotated[Account, Depends(require_account)]


@router.get("/jobs")
def list_jobs(kind: MediaKind, account: SignedInAccount) -> list[MediaJobView]:
    return store.list_jobs(account.id, kind)


@router.post("/jobs", status_code=202)
async def start_job(request: GenerateMedia, account: SignedInAccount) -> MediaJobView:
    job, created = await run_in_threadpool(store.reserve, account.id, request)
    if not created:
        return job
    try:
        task_id = await provider.submit(request)
    except provider.ProviderFailure as error:
        return await run_in_threadpool(store.finish_submission, job.id, error=str(error))
    return await run_in_threadpool(store.finish_submission, job.id, provider_id=task_id)


@router.get("/jobs/{job_id}")
def get_job(job_id: UUID, account: SignedInAccount) -> MediaJobView:
    return store.get_job(account.id, job_id)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: UUID, kind: MediaKind, account: SignedInAccount) -> None:
    store.delete_job(account.id, job_id, kind)


@router.get("/jobs/{job_id}/file")
def get_file(job_id: UUID, account: SignedInAccount, download: bool = False) -> FileResponse:
    job = store.get_job(account.id, job_id)
    path = provider.saved_file(job_id, job.kind)
    if job.status != "succeeded" or not path.is_file():
        raise HTTPException(404, "生成文件尚未保存或已不可用。")
    suffix, media_type, _ = provider.FILES[job.kind]
    return FileResponse(
        path, media_type=media_type, filename=f"eduploit-{job.kind}-{str(job_id)[:8]}{suffix}",
        content_disposition_type="attachment" if download else "inline",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
