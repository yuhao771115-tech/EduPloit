import asyncio
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.lesson_video import store
from app.lesson_video.lesson import plan_lesson
from app.lesson_video.models import LessonJob
from app.lesson_video.render import RenderFailure, render_video, renderer_paths, video_path
from app.lesson_video.voice import voice_lesson
from app.media_agent.provider import ProviderFailure


logger = logging.getLogger(__name__)


async def build_job(job: LessonJob) -> None:
    try:
        async with asyncio.timeout(285):
            await run_in_threadpool(renderer_paths)
            plan = job.plan or await plan_lesson(job.user_id, job.prompt)
            if not await run_in_threadpool(store.update, job, "voicing", plan=plan):
                return
            clips = await voice_lesson(plan, job.presenter)
            if not await run_in_threadpool(store.update, job, "rendering"):
                return
            destination = video_path(job.id)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=destination.parent, prefix=".render-") as work:
                draft, duration = await run_in_threadpool(render_video, plan, clips, job.presenter, Path(work))
                await run_in_threadpool(store.publish, job, draft, destination, duration)
    except asyncio.CancelledError:
        await run_in_threadpool(store.update, job, "queued")
        raise
    except (ProviderFailure, RenderFailure) as error:
        await run_in_threadpool(store.update, job, "failed", error=str(error))
    except HTTPException as error:
        await run_in_threadpool(store.update, job, "failed", error=str(error.detail))
    except TimeoutError:
        await run_in_threadpool(store.update, job, "failed", error="生成超时，可缩小题目范围后重试。")
    except Exception as error:
        logger.warning("Lesson video job %s failed: %s", job.id, type(error).__name__)
        await run_in_threadpool(store.update, job, "failed", error="视频生成中断，请重试。")


async def poll_lesson_videos() -> None:
    while True:
        try:
            job = await run_in_threadpool(store.claim)
            if job:
                await build_job(job)
                continue
        except Exception as error:
            logger.warning("Lesson video polling failed: %s", type(error).__name__)
            await asyncio.sleep(12)
        await asyncio.sleep(2)
