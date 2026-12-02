from collections.abc import Sequence
from json import dumps
import re
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection
from starlette.concurrency import run_in_threadpool

from app import database
from app.course_practice import TrainingPlan, generated_plan, resolve as resolve_practice
from app.course_practice_bank import MODULES as DATA_STRUCTURES_OUTLINE, NETWORK, TCP
from app.course_reading import ReadingGuide
from app.knowledge_graph import GraphView
from app.learning_chat.handout import Handout
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.activity import activity_view, course_key
from app.profile_demo.chat_evidence import ChatObservation, GUIDANCE
from app.profile_demo.models import Profile, Shape
from app.profile_demo.qwen import request_json
from app.profile_demo.suggestions import SuggestionDraft


router = APIRouter(prefix="/api/profile-demo/course-resources", tags=["course-resources"])
SignedIn = Annotated[Account, Depends(require_account)]
ResourceKind = Literal["handout", "graph", "video", "practice", "reading"]
RESOURCE_KINDS: tuple[ResourceKind, ...] = ("handout", "graph", "video", "practice", "reading")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
READING_TERMS = r"(?:个性化)?(?:拓展阅读|延伸阅读|阅读导读|阅读资料|阅读材料)"


class CoursePlan(Shape):
    course: Label
    topic: Label
    scope: Literal["overview", "topic"]
    objectives: list[Label] = Field(min_length=1, max_length=4)
    outline: list[Label] = Field(min_length=2, max_length=10)
    learner_focus: Description
    example: Description
    preferred: ResourceKind
    requested: list[ResourceKind] = Field(default_factory=list, max_length=5)
    reading_minutes: int | None = Field(default=None, ge=1, le=180)
    practice_demand: Annotated[str, StringConstraints(max_length=240)] | None = None
    practice_plan: TrainingPlan | None = None

    @model_validator(mode="after")
    def check_outline(self) -> "CoursePlan":
        if len(set(self.outline)) != len(self.outline):
            raise ValueError("课程目录各条目必须使用不同标题。")
        return self

    @property
    def kinds(self) -> tuple[ResourceKind, ...]:
        selected = self.requested or RESOURCE_KINDS
        return tuple(kind for kind in RESOURCE_KINDS if kind in selected)

    def brief(self) -> str:
        data = self.model_dump(exclude={"preferred", "requested", "reading_minutes", "practice_demand", "practice_plan"})
        if self.scope == "overview":
            data["requirement"] = "交付整门课程的导览，按目录覆盖所有课程模块，重点解释模块关系与学习顺序。"
        else:
            data["requirement"] = "聚焦本轮知识点，结合具体例子解释，保留必要的上位知识与易混概念。"
        return "按以下共享学习方案生成本轮资源。\n" + dumps(data, ensure_ascii=False)


class StudyDecision(Shape):
    action: Literal["answer", "clarify", "resources"]
    reply: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1100)]
    plan: CoursePlan | None = None
    profile_suggestion: SuggestionDraft | None = None
    profile_observation: ChatObservation | None = None

    @model_validator(mode="after")
    def check_plan(self) -> "StudyDecision":
        if (self.action == "resources") != (self.plan is not None):
            raise ValueError("资源请求需要方案，澄清和答疑可直接回复。")
        return self


class BundleReference(Shape):
    id: UUID
    plan: CoursePlan


class ResourceCard(Shape):
    kind: ResourceKind
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    stage: str | None = None
    error: str | None = None
    handout: Handout | None = None
    graph: GraphView | None = None
    video_id: UUID | None = None
    practice_id: UUID | None = None
    reading: ReadingGuide | None = None
    completed: bool = False


class ResourceBundle(BundleReference):
    cards: list[ResourceCard]


def profile_context(user_id: UUID, message: str, previous: CoursePlan | None) -> tuple[int | None, dict]:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT p.version, p.snapshot FROM learner_profiles l
            JOIN profile_versions p ON p.user_id = l.user_id AND p.version = l.current_version
            WHERE l.user_id = :user_id
        """), {"user_id": user_id}).one_or_none()
        activity = activity_view(connection, user_id, ZoneInfo("UTC"))
    profile = Profile.model_validate({key: val for key, val in row.snapshot.items() if key in Profile.model_fields}) if row else Profile()
    matched = [course for course in activity.courses if course.key in course_key(message)
               or (previous is not None and course_key(previous.course) == course.key)]
    return row.version if row else None, {
        "course_background": [item.model_dump(mode="json", exclude_none=True, exclude={"topic_assessments"})
                              for item in profile.knowledge_base[:8]],
        "course_gaps": [item.model_dump(exclude={"evidence"}, exclude_none=True)
                        for item in profile.learning_difficulties.course_gaps[:8]],
        "current_difficulties": [item.label for item in profile.learning_difficulties.current],
        "recent_goals": [item.label for item in profile.learning_goals.recent],
        "topic_assessments": [{"course": item.subject, "topic": assessment.topic, "status": assessment.status,
                               "reason": assessment.reason}
                              for item in profile.knowledge_base[:8] if course_key(item.subject) in {course.key for course in matched}
                              for assessment in item.topic_assessments[:5]],
        "time": profile.learning_time.model_dump(exclude_none=True),
        "preferences": profile.resource_preferences.model_dump(exclude_none=True),
        "observed_session_minutes": activity.usual_minutes,
        "relevant_activity": [course.model_dump(include={"subject", "topics", "skills", "repeated_errors"}) for course in matched[:2]],
    }


STUDY_PROMPT = (
    "你负责课程学习对话的资源编排。根据当前消息和对话上下文判断用户这一轮的意图。"
    "当用户说想学习一门课、一个知识点，或在已知课程中只回复章节名，例如『队列』，返回 resources 并给出教学方案。"
    "宽泛需求仍采用 overview，topic 为课程本身，outline 列出整门课的知识架构。画像用于安排学习顺序和推荐先看哪类资源，保留课程全貌。"
    "具体需求采用 topic，course 沿用当前相关课程，topic 保留当前知识点。outline 细化该主题，例子和难度结合本轮要求与相关画像。"
    "用户只明确要部分资源时填 requested，对应 handout、graph、video、practice、reading。"
    "题单、做题或交互练习对应 practice，拓展阅读、延伸阅读和阅读导读对应 reading。"
    "否则 requested 留空，系统同时生成讲义、图谱、视频、题单和拓展阅读。所有学科、课程主题和知识点均可编排题单。"
    "用户在本轮明确给出阅读或学习的时间预算时，将分钟数填入 reading_minutes；没有给出则留空。"
    "改写同一学习需求时照常返回 resources。practice_plan 和 practice_demand 由系统设置，请留空。"
    "遇到不确定的错字或指代且会改变课程主题时返回 clarify，reply 提出一句确认问题。"
    "用户确认后按已确认知识点生成。对课程或知识点的具体追问，例如『队列在广度优先搜索里怎么用？』，仍返回 resources。"
    "问候、非学习闲聊、或明确表示只要文字答复时返回 answer。"
    "本轮明确要求优先。画像中的课程基础是用户自述，相关活动的 topics 是接触记录，skills 是实测样本。"
    "observed_session_minutes 是平台观察到的分段参考，已确认的学习预算优先。"
    "只有当前消息明确表达个人画像的持续变化时才填写 profile_suggestion，否则留空。近期学习目标使用 profile_observation.goals。"
    "只提出一项建议，quote 必须包含完整限定语并逐字取自当前消息，时间用用户原句，"
    "resource 的 value 选图文讲义、知识图谱、讲解视频或拓展阅读。"
    "feedback 的 value 选先给提示、指出错因、分步讲解之一。具体课程的当次任务、临时需求和普通提问不生成画像建议。"
    "reply 用简洁文字说明本轮学习内容，"
    "生成状态与资源卡由系统展示。只返回 JSON，不声称读过未提供的教材。"
    "按下列规则填写 profile_observation。即使 action 为 answer，明确的课程学习或备考陈述仍可记录。"
    + GUIDANCE
)


def resolve_practice_turn(message: str, previous: CoursePlan | None) -> TrainingPlan | None:
    practice = resolve_practice(message)
    topic = re.sub(
        r"我要|我想|帮我|给我|请|生成|练习题|简答题|主观题|交互练习|题单|训练|"
        r"[0-9一二两三四五六七八九十]+\s*道|[\s的。！？!?]+", "", message,
    )
    if practice and course_key(topic) in {course_key(item) for item in (practice.title, *practice.modules, *practice.focus)}:
        return practice
    if topic or previous is None:
        return None
    return resolve_practice(f"{previous.topic} {message}", course=previous.course, overview=previous.scope == "overview")


def training_from_course(plan: CoursePlan, demand: str = "") -> TrainingPlan:
    topic = plan.topic
    seed = resolve_practice(f"{topic} {demand}" if demand else topic, course=plan.course,
                            overview=plan.scope == "overview")
    if seed and course_key(topic) in {course_key(item) for item in (seed.title, *seed.modules, *seed.focus)}:
        return seed
    modules = plan.outline if plan.scope == "overview" else [topic]
    return generated_plan(plan.course, topic, modules, plan.objectives, plan.learner_focus, demand)


async def plan_turn(user_id: UUID, message: str, history: Sequence[tuple[str, str]], previous: CoursePlan | None) -> tuple[StudyDecision, int | None]:
    normalized = "".join(message.split()).rstrip("。！!？?")
    explicit_practice = re.search(r"题单|交互练习|练习题|简答题|主观题|(?:我要|我想|帮我|给我)训练", normalized)
    number_of_questions = re.search(r"^(?:(?:给我|出|生成|来))?[0-9一二两三四五六七八九十]+道", normalized)
    reading_mentioned = bool(re.search(READING_TERMS, normalized))
    omit_reading = bool(re.search(r"(?:不要|不需要|不用|不看|不生成)(?:生成|看|给我)?" + READING_TERMS, normalized))
    reading_requested = reading_mentioned and not omit_reading
    only_reading = reading_requested and bool(re.search(r"只(?:想|要|需要|看|生成)|仅(?:需|要|看|生成)", normalized)) and not (
        explicit_practice or number_of_questions or re.search(r"讲义|图谱|视频|动画|实操", normalized)
    )
    other_resources = re.search(
        r"(?:只(?:生成|要|看|给我)?|不要|不需要|生成|制作|给我|用|画)(?:一份|一个|一张|一段)?"
        r"(?:图文讲义|讲义|知识图谱|图谱|讲解视频|教学视频|视频(?=[、和与，且]|$)|动画|编程实操)",
        normalized,
    )
    practice_only = bool((explicit_practice or number_of_questions) and not (other_resources or reading_requested))
    if practice_only:
        practice = resolve_practice_turn(message, previous)
        if practice:
            profile_version, _ = await run_in_threadpool(profile_context, user_id, message, previous)
            plan = CoursePlan(
                course=practice.course, topic=practice.title, scope="overview" if practice.title == practice.course else "topic",
                objectives=[f"检查{practice.title}的掌握情况"], outline=practice.modules if len(practice.modules) >= 2
                else [practice.title, "错题复习"], learner_focus="根据独立作答安排练习",
                example="结合题目解析复习", preferred="practice", requested=["practice"], practice_plan=practice,
            )
            return StudyDecision(action="resources", plan=plan, reply=f"为你准备一份{practice.title}题单。"), profile_version
    profile_version, profile = await run_in_threadpool(profile_context, user_id, message, previous)
    overview = bool(re.fullmatch(r"(?:(?:我?(?:想要|想|要)|带我|帮我|请帮我|请)?(?:学习|学|复习)(?:一下)?)?数据结构(?:这门课)?", normalized))
    decision = await request_json(STUDY_PROMPT, {
        "message": message,
        "recent_turns": [(question[:500], reply[:500]) for question, reply in history[-3:]],
        "previous_plan": previous.model_dump(include={"course", "topic", "scope", "outline"}) if previous else None,
        "confirmed_overview": "数据结构" if overview else None,
        "course_outline": DATA_STRUCTURES_OUTLINE if overview else None,
        "learner": profile,
    }, StudyDecision, 1800, timeout_seconds=20, stream=True)
    if overview:
        if decision.plan is None:
            raise HTTPException(502, "课程导览暂未生成，学习需求已保留，可以重试。")
        plan = decision.plan.model_copy(update={
            "course": "数据结构", "topic": "数据结构", "scope": "overview", "outline": list(DATA_STRUCTURES_OUTLINE),
        })
        decision = decision.model_copy(update={"plan": plan})
    plan = decision.plan
    if plan:
        network_training = resolve_practice(message, course=NETWORK)
        if network_training and course_key(plan.topic) in {"tcp", "传输控制协议"}:
            plan = plan.model_copy(update={"course": NETWORK, "topic": TCP, "scope": "topic"})
        requested = list(plan.requested)
        if practice_only:
            requested = ["practice"]
        elif only_reading:
            requested = ["reading"]
        elif not requested or not (other_resources or reading_mentioned or explicit_practice or number_of_questions):
            requested = list(RESOURCE_KINDS)
        else:
            if (explicit_practice or number_of_questions) and "practice" not in requested:
                requested.append("practice")
            if reading_requested and "reading" not in requested:
                requested.append("reading")
        if omit_reading:
            requested = [kind for kind in requested if kind != "reading"] or [kind for kind in RESOURCE_KINDS if kind != "reading"]
        practice_plan = training_from_course(plan, message) if "practice" in requested else None
        plan = plan.model_copy(update={"requested": requested, "practice_plan": practice_plan, "practice_demand": None,
                                       "preferred": plan.preferred if plan.preferred in requested else requested[0]})
        decision = decision.model_copy(update={"plan": plan})
    return decision, profile_version


def enqueue(connection: Connection, user_id: UUID, thread_id: UUID, request_id: UUID, plan: CoursePlan,
            profile_version: int | None) -> BundleReference:
    task = connection.execute(text("""
        INSERT INTO learning_tasks (conversation_id, user_id, goal, scenario)
        VALUES (:thread_id, :user_id, :course, 'course')
        ON CONFLICT (conversation_id) DO UPDATE SET goal = EXCLUDED.goal,
            version = learning_tasks.version + CASE WHEN learning_tasks.goal <> EXCLUDED.goal THEN 1 ELSE 0 END,
            updated_at = now()
        RETURNING id, version
    """), {"thread_id": thread_id, "user_id": user_id, "course": plan.course}).one()
    bundle_id = connection.scalar(text("""
        INSERT INTO generation_jobs (user_id, task_id, profile_version, task_version, idempotency_key, task_snapshot)
        VALUES (:user_id, :task_id, :profile, :version, :key, CAST(:snapshot AS jsonb)) RETURNING id
    """), {"user_id": user_id, "task_id": task.id, "profile": profile_version, "version": task.version,
           "key": f"study:{thread_id}:{request_id}", "snapshot": dumps({"course_resource_plan": plan.model_dump(mode="json")})})
    connection.execute(text("""
        INSERT INTO generation_job_items (job_id, task_id, user_id, resource_type)
        SELECT :job, :task, :user_id, unnest(CAST(:kinds AS text[]))
    """), {"job": bundle_id, "task": task.id, "user_id": user_id, "kinds": list(plan.kinds)})
    return BundleReference(id=bundle_id, plan=plan)


def read_bundle(bundle_id: UUID, user_id: UUID) -> ResourceBundle:
    with database.get_engine().connect() as connection:
        job = connection.execute(text("""
            SELECT task_snapshot -> 'course_resource_plan' AS plan FROM generation_jobs
            WHERE id = :job AND user_id = :user_id AND task_snapshot ? 'course_resource_plan'
        """), {"job": bundle_id, "user_id": user_id}).one_or_none()
        if job is None:
            raise HTTPException(404, "未找到这组学习资源。")
        rows = connection.execute(text("""
            SELECT i.resource_type, i.status, i.error_code, i.lesson_job_id, v.status AS video_stage, r.content,
                   completion.bundle_id IS NOT NULL AS completed
            FROM generation_job_items i
            LEFT JOIN lesson_video_jobs v ON v.id = i.lesson_job_id AND v.user_id = i.user_id
            LEFT JOIN learning_resources r ON r.job_item_id = i.id AND r.status = 'published'
            LEFT JOIN study_resource_completions completion ON completion.bundle_id = i.job_id
                AND completion.user_id = i.user_id AND completion.resource_type = i.resource_type
            WHERE i.job_id = :job AND i.user_id = :user_id
        """), {"job": bundle_id, "user_id": user_id}).all()
    records = {row.resource_type: row for row in rows}
    cards = []
    for kind in RESOURCE_KINDS:
        row = records.get(kind)
        if row is None:
            continue
        cards.append(ResourceCard(
            kind=kind, status=row.status, stage=row.video_stage, error=row.error_code,
            handout=row.content if kind == "handout" else None,
            graph=row.content if kind == "graph" else None,
            video_id=row.lesson_job_id if kind == "video" and row.status == "succeeded" else None,
            practice_id=row.content["id"] if kind == "practice" and row.content else None,
            reading=row.content if kind == "reading" else None,
            completed=row.completed,
        ))
    return ResourceBundle(id=bundle_id, plan=job.plan, cards=cards)


def refresh_status(connection: Connection, bundle_id: UUID) -> None:
    connection.execute(text("SELECT id FROM generation_jobs WHERE id = :job FOR UPDATE"), {"job": bundle_id})
    connection.execute(text("""
        UPDATE generation_jobs SET status = (
            SELECT CASE
                WHEN bool_and(status = 'queued') THEN 'queued'
                WHEN bool_or(status IN ('queued', 'running')) THEN 'running'
                WHEN bool_and(status = 'succeeded') THEN 'succeeded'
                WHEN bool_or(status = 'succeeded') THEN 'partial'
                ELSE 'failed' END
            FROM generation_job_items WHERE job_id = :job
        ), updated_at = now() WHERE id = :job
    """), {"job": bundle_id})


@router.get("/{bundle_id}")
def bundle(bundle_id: UUID, account: SignedIn) -> ResourceBundle:
    return read_bundle(bundle_id, account.id)


@router.post("/{bundle_id}/{kind}/retry")
def retry(bundle_id: UUID, kind: ResourceKind, account: SignedIn) -> ResourceBundle:
    with database.get_engine().begin() as connection:
        changed = connection.execute(text("""
            UPDATE generation_job_items i SET status = 'queued', error_code = NULL, lesson_job_id = NULL,
                lease_until = NULL, updated_at = now()
            FROM generation_jobs j WHERE j.id = i.job_id AND j.task_snapshot ? 'course_resource_plan'
              AND i.job_id = :job AND i.user_id = :user_id AND i.resource_type = :kind AND i.status = 'failed'
        """), {"job": bundle_id, "user_id": account.id, "kind": kind})
        if changed.rowcount:
            refresh_status(connection, bundle_id)
    return read_bundle(bundle_id, account.id)
