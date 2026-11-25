import asyncio
from datetime import UTC, datetime, timedelta
import logging

from starlette.concurrency import run_in_threadpool

from app.media_agent import provider, store
from app.media_agent.models import MediaJob


logger = logging.getLogger(__name__)


async def refresh(job: MediaJob) -> None:
    if not job.provider_task_id or datetime.now(UTC) - job.created_at >= timedelta(hours=24):
        await run_in_threadpool(store.update_status, job, "failed", error="生成任务已过期，请重新生成。")
        return
    try:
        status, result = await provider.query(job.provider_task_id, job.kind)
        if result is not None:
            await provider.save_result(job.id, job.kind, result)
        await run_in_threadpool(store.update_status, job, status, delay=10 if job.kind == "image" else 15)
    except provider.ProviderFailure as failure:
        if failure.transient:
            await run_in_threadpool(store.update_status, job, job.status, error="模型服务连接暂时中断，正在自动重试。", delay=30)
        else:
            await run_in_threadpool(store.update_status, job, "failed", error=str(failure))


async def poll_media_jobs() -> None:
    while True:
        try:
            jobs = await run_in_threadpool(store.claim_jobs)
            results = await asyncio.gather(*(refresh(job) for job in jobs), return_exceptions=True)
            for failure in results:
                if isinstance(failure, Exception):
                    logger.warning("Media generation polling failed: %s", type(failure).__name__)
        except Exception as failure:
            logger.warning("Could not query media jobs: %s", type(failure).__name__)
            await asyncio.sleep(15)
        await asyncio.sleep(3)
