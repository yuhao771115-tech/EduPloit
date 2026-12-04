import asyncio
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Response
from pydantic import BaseModel
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.algorithm_agent.router import router as algorithm_router
from app.course_practice import router as course_practice_router
from app.course_resources import router as course_resources_router
from app.course_resource_worker import poll_course_resources
from app.custom_agents import router as custom_agents_router
from app.database import get_engine
from app.job_interview import router as job_interview_router
from app.interview_practice import router as interview_practice_router
from app.diagram_agent import router as diagram_router
from app.knowledge_graph import router as knowledge_graph_router
from app.learning_chat.router import router as learning_chat_router
from app.lesson_video.router import router as lesson_video_router
from app.lesson_video.worker import poll_lesson_videos
from app.media_agent.router import router as media_router
from app.media_agent.worker import poll_media_jobs
from app.plan_checklist import router as plan_checklist_router
from app.presentation_agent.router import router as presentation_router
from app.profile_demo.router import router as profile_demo_router
from app.prompt_refinement import router as prompt_refinement_router
from app.resource_recommendations import router as resource_recommendations_router
from app.resume_agent import router as resume_router
from app.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    workers = [asyncio.create_task(poll_media_jobs()), asyncio.create_task(poll_lesson_videos())]
    workers.extend(asyncio.create_task(poll_course_resources()) for _ in range(3))
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


app = FastAPI(title="EduPloit API", lifespan=lifespan)
app.include_router(profile_demo_router)
app.include_router(algorithm_router)
app.include_router(learning_chat_router)
app.include_router(job_interview_router)
app.include_router(interview_practice_router)
app.include_router(resume_router)
app.include_router(course_resources_router)
app.include_router(course_practice_router)
app.include_router(custom_agents_router)
app.include_router(presentation_router)
app.include_router(media_router)
app.include_router(lesson_video_router)
app.include_router(diagram_router)
app.include_router(knowledge_graph_router)
app.include_router(plan_checklist_router)
app.include_router(prompt_refinement_router)
app.include_router(resource_recommendations_router)
redis_client = Redis.from_url(
    get_settings().redis_url,
    socket_connect_timeout=2,
    socket_timeout=2,
)


class Readiness(BaseModel):
    status: Literal["ready", "unavailable"]
    pgvector: bool
    redis: bool


@app.get("/api/health/live")
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/api/health/ready")
def readiness(response: Response) -> Readiness:
    pgvector_ready = check_pgvector()
    redis_ready = check_redis()
    ready = pgvector_ready and redis_ready
    if not ready:
        response.status_code = 503
    return Readiness(
        status="ready" if ready else "unavailable",
        pgvector=pgvector_ready,
        redis=redis_ready,
    )


def check_pgvector() -> bool:
    if not get_settings().postgres_password:
        return False
    try:
        with get_engine().connect() as connection:
            distance = connection.scalar(text("SELECT '[1,0]'::vector <=> '[1,0]'::vector"))
    except SQLAlchemyError:
        return False
    return distance == 0


def check_redis() -> bool:
    try:
        return bool(redis_client.ping())
    except RedisError:
        return False
