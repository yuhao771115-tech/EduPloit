import asyncio
import logging
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.engine import Connection
from starlette.concurrency import run_in_threadpool

from app import database
from app.course_practice import PracticeReference, create_set, prepare_generated
from app.course_practice_bank import Question
from app.course_reading import ReadingGuide, generate_reading
from app.course_resources import CoursePlan, Description, Label, ResourceKind, refresh_status, training_from_course
from app.knowledge_graph import Concept, ConceptDetails, GraphView, Relation, generate_graph
from app.learning_chat.handout import generate_course_handout
from app.lesson_video import store as video_store
from app.lesson_video.lesson import LESSON_PROMPT
from app.lesson_video.models import CreateLesson, LessonPlan
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json


logger = logging.getLogger(__name__)


class WorkItem(Shape):
    id: UUID
    job_id: UUID
    task_id: UUID
    user_id: UUID
    resource_type: ResourceKind
    attempt_count: int
    profile_version: int | None = None
    plan: CoursePlan


class ModuleConcept(Shape):
    name: Label
    definition: Description


class ModuleExplanation(Shape):
    number: int = Field(ge=1, le=10)
    definition: Description
    key_points: list[Description] = Field(min_length=2, max_length=3)
    example: Description
    concepts: list[ModuleConcept] = Field(min_length=1, max_length=2)


class OverviewExplanations(Shape):
    summary: Description
    modules: list[ModuleExplanation] = Field(min_length=2, max_length=10)


async def overview_graph(plan: CoursePlan) -> GraphView:
    explanations = await request_json(
        "为课程导览知识图谱填写简短的模块释义、两个学习要点、一个应用示例和一到两个有名称与释义的下位知识点。"
        "按 modules 的编号逐条给出一个结果，每个编号恰好出现一次，覆盖所有模块。"
        "summary 解释课程的主要内容，资料版本未知时使用通用课程口径。只返回 JSON。",
        {"course": plan.course, "learner_focus": plan.learner_focus,
         "modules": [{"number": index, "title": title} for index, title in enumerate(plan.outline, 1)]},
        OverviewExplanations, 3900, timeout_seconds=40, stream=True,
    )
    modules = {item.number: item for item in explanations.modules}
    if len(modules) != len(explanations.modules) or set(modules) != set(range(1, len(plan.outline) + 1)):
        raise HTTPException(502, "图谱未覆盖完整课程目录，可以重试。")
    nodes = [Concept(id="course", name=plan.course, aliases=[], summary=explanations.summary,
                     details=ConceptDetails(definition=explanations.summary, key_points=plan.objectives, example=plan.example))]
    relations = []
    for index, title in enumerate(plan.outline, 1):
        item = modules[index]
        identifier = f"module_{index}"
        nodes.append(Concept(id=identifier, name=title, aliases=[], summary=item.definition,
                             details=ConceptDetails(definition=item.definition, key_points=item.key_points, example=item.example)))
        relations.append(Relation(source="course", target=identifier, kind="contains", reason=item.definition))
        for position, concept in enumerate(item.concepts, 1):
            child_id = f"{identifier}_{position}"
            nodes.append(Concept(id=child_id, name=concept.name, aliases=[], summary=concept.definition))
            relations.append(Relation(source=identifier, target=child_id, kind="contains", reason=concept.definition))
    return GraphView(title=f"{plan.course}课程知识架构", subject=plan.course, version="course-v1", root_id="course",
                     nodes=nodes, sources=[], relations=relations, focus_ids=[], recommended_ids=[], assessments={})


def claim() -> WorkItem | None:
    with database.get_engine().begin() as connection:
        expired = connection.execute(text("""
            WITH stale AS (
                SELECT i.id FROM generation_job_items i JOIN generation_jobs j ON j.id = i.job_id
                WHERE j.task_snapshot ? 'course_resource_plan' AND i.status = 'running'
                  AND i.lesson_job_id IS NULL AND i.lease_until <= now()
                LIMIT 1 FOR UPDATE OF i SKIP LOCKED
            )
            UPDATE generation_job_items i SET status = 'failed', lease_until = NULL,
                error_code = '生成中断，可以重试。', updated_at = now()
            FROM stale WHERE i.id = stale.id RETURNING i.job_id
        """)).scalar_one_or_none()
        if expired is not None:
            refresh_status(connection, expired)
            return None
        row = connection.execute(text("""
            WITH pending AS (
                SELECT i.id, j.profile_version, j.task_snapshot -> 'course_resource_plan' AS plan
                FROM generation_job_items i JOIN generation_jobs j ON j.id = i.job_id
                WHERE j.task_snapshot ? 'course_resource_plan' AND i.status = 'queued'
                ORDER BY i.updated_at, i.created_at, i.id LIMIT 1 FOR UPDATE OF i SKIP LOCKED
            )
            UPDATE generation_job_items i SET status = 'running', attempt_count = attempt_count + 1,
                lease_until = now() + interval '3 minutes', updated_at = now()
            FROM pending WHERE i.id = pending.id
            RETURNING i.id, i.job_id, i.task_id, i.user_id, i.resource_type, i.attempt_count, pending.profile_version, pending.plan
        """)).mappings().one_or_none()
        if row is None:
            return None
        refresh_status(connection, row["job_id"])
        return WorkItem.model_validate(row)


def publish(connection: Connection, item_id: UUID, content: Shape) -> UUID:
    resource_id = connection.execute(text("""
        INSERT INTO learning_resources (task_id, user_id, job_item_id, resource_type, review_status, status, content, published_at)
        SELECT task_id, user_id, id, resource_type, 'approved', 'published', CAST(:content AS jsonb), now()
        FROM generation_job_items WHERE id = :id RETURNING id
    """), {"id": item_id, "content": content.model_dump_json()}).scalar_one()
    if isinstance(content, ReadingGuide):
        connection.execute(text("""
            INSERT INTO resource_citations (resource_id, chunk_id) VALUES (:resource, :chunk)
        """), [{"resource": resource_id, "chunk": step.source.chunk_id} for step in content.steps])
    return resource_id


def finish(item: WorkItem, *, status: str, content: Shape | None = None, error: str | None = None,
           generated_questions: list[Question] | None = None) -> None:
    with database.get_engine().begin() as connection:
        result = connection.execute(text("""
            UPDATE generation_job_items SET status = :status, lease_until = NULL, error_code = :error, updated_at = now()
            WHERE id = :id AND status = 'running' AND attempt_count = :attempt AND lesson_job_id IS NULL
        """), {"id": item.id, "attempt": item.attempt_count, "status": status, "error": error})
        if result.rowcount:
            if item.resource_type == "practice" and status == "succeeded":
                plan = item.plan.practice_plan or training_from_course(item.plan, item.plan.practice_demand or "")
                set_id = uuid4()
                resource_id = publish(connection, item.id, PracticeReference(id=set_id))
                create_set(connection, item.user_id, item.id, plan, set_id=set_id, job_id=item.job_id,
                           task_id=item.task_id, resource_id=resource_id, profile_version=item.profile_version,
                           generated_questions=generated_questions)
            elif content is not None:
                publish(connection, item.id, content)
            refresh_status(connection, item.job_id)


class PublishedVideo(Shape):
    id: UUID


def reconcile_video() -> None:
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            SELECT i.id, i.job_id, v.id AS video_id, v.status, v.error
            FROM generation_job_items i JOIN lesson_video_jobs v ON v.id = i.lesson_job_id AND v.user_id = i.user_id
            WHERE i.status = 'running' AND v.status IN ('succeeded', 'failed')
            LIMIT 1 FOR UPDATE OF i SKIP LOCKED
        """)).one_or_none()
        if row is None:
            return
        connection.execute(text("""
            UPDATE generation_job_items SET status = :status, error_code = :error, updated_at = now() WHERE id = :id
        """), {"id": row.id, "status": row.status, "error": row.error})
        if row.status == "succeeded":
            publish(connection, row.id, PublishedVideo(id=row.video_id))
        refresh_status(connection, row.job_id)


def queue_video(item: WorkItem, plan: LessonPlan) -> None:
    with database.get_engine().begin() as connection:
        owned = connection.scalar(text("""
            SELECT id FROM generation_job_items
            WHERE id = :id AND status = 'running' AND attempt_count = :attempt AND lesson_job_id IS NULL FOR UPDATE
        """), {"id": item.id, "attempt": item.attempt_count})
        if owned is None:
            return
        request = CreateLesson(request_id=uuid5(item.id, str(item.attempt_count)),
                               prompt=f"{item.plan.course} · {item.plan.topic}", presenter="female")
        job = video_store.reserve_on(connection, item.user_id, request, plan)
        connection.execute(text("""
            UPDATE generation_job_items SET lesson_job_id = :video, lease_until = NULL, updated_at = now() WHERE id = :id
        """), {"id": item.id, "video": job.id})


async def build(item: WorkItem) -> None:
    try:
        if item.resource_type == "practice":
            plan = item.plan.practice_plan or training_from_course(item.plan, item.plan.practice_demand or "")
            generated = await prepare_generated(item.user_id, plan, profile_version=item.profile_version)
            await run_in_threadpool(finish, item, status="succeeded", generated_questions=generated)
            return
        if item.resource_type == "video":
            plan = await request_json(
                LESSON_PROMPT + "\n以共享方案为准。若范围是课程导览，用短片介绍主要模块和学习顺序，勿缩成单节知识点。",
                {"course_plan": item.plan.model_dump()}, LessonPlan, 2200, timeout_seconds=26, stream=True,
            )
            await run_in_threadpool(queue_video, item, plan)
            return
        if item.resource_type == "reading":
            content = await generate_reading(item.plan, item.user_id, item.profile_version)
        elif item.resource_type == "handout":
            outline = item.plan.outline if item.plan.scope == "overview" else ()
            content = await generate_course_handout(item.plan.brief(), outline)
        elif item.plan.scope == "overview":
            content = await overview_graph(item.plan)
        else:
            content = await generate_graph(item.plan.brief())
        await run_in_threadpool(finish, item, status="succeeded", content=content)
    except asyncio.CancelledError:
        await run_in_threadpool(finish, item, status="queued")
        raise
    except Exception as error:
        logger.warning("Course resource %s (%s) failed: %s", item.id, item.resource_type, type(error).__name__)
        message = str(error.detail) if isinstance(error, HTTPException) else "这项资源生成失败，可以重试。"
        await run_in_threadpool(finish, item, status="failed", error=message)


async def poll_course_resources() -> None:
    while True:
        try:
            await run_in_threadpool(reconcile_video)
            item = await run_in_threadpool(claim)
            if item is not None:
                await build(item)
                continue
        except Exception as error:
            logger.warning("Course resource polling failed: %s", type(error).__name__)
        await asyncio.sleep(2)
