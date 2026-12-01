from collections import defaultdict
from datetime import datetime
from json import dumps
import random
import re
from typing import Annotated, Literal
import unicodedata
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection, Row
from starlette.concurrency import run_in_threadpool

from app import database
from app.course_practice_bank import (
    BANK, COURSE, MODULES, NETWORK, SHORT_BANK, TCP, TCP_BANK, TCP_SHORT_BANK, TCP_SOURCE, TREE,
    Question, numeric_questions, traversal_questions,
)
from app.course_practice_generation import generate_questions, resolve_topic
from app.course_practice_grading import MAX_SHORT_ANSWER, Transcription, grade_short_answers, read_answer_image
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.chat_profile import sync_chat_profile
from app.profile_demo.course_identity import course_key
from app.profile_demo.models import Shape


router = APIRouter(prefix="/api/profile-demo/course-practice", tags=["course-practice"])
SignedIn = Annotated[Account, Depends(require_account)]
Answer = Annotated[str, StringConstraints(max_length=MAX_SHORT_ANSWER)]
RUBRIC = "course-practice-v1"
CATALOG = "data-structures-v1"
TCP_CATALOG = "computer-networks-tcp-v1"
GENERATED_CATALOG = "generated-course-v1"
TCP_TOPIC = re.compile(r"(?<![A-Za-z0-9])TCP(?![A-Za-z0-9])|传输控制协议", re.I)
UNSUPPORTED_COURSE = re.compile(r"数据库|操作系统|计算机组成|离散数学")
FILL_TYPES = {"integer", "sequence"}
ALIASES = (
    ("基本概念", "复杂度"), ("线性表", "顺序表", "链表"), ("栈", "队列"), ("广义表", "数组", "串匹配"),
    ("树、二叉树和堆", "二叉树", "遍历重建", "树遍历", "遍历", "前序", "中序", "后序", "堆", "树"),
    ("图遍历", "图的表示", "广度优先", "深度优先", "图"),
    ("查找", "散列", "哈希"), ("内部排序", "归并排序", "排序"), ("外部排序", "多路归并"),
)
SKILLS = {item.skill for item in BANK}
SKILLS.update(("中序遍历", "前序遍历", "后序遍历"))


class TrainingPlan(Shape):
    title: str
    modules: list[str] = Field(min_length=1, max_length=10)
    course: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = COURSE
    focus: list[str] = Field(default_factory=list)
    count: int = Field(ge=1, le=20)
    difficulty: Literal["基础", "应用"] | None = None
    short_only: bool = False
    catalog: str = CATALOG
    objectives: list[str] = Field(default_factory=list, max_length=4)
    learner_focus: str = ""
    demand: str = ""


class SetRequest(Shape):
    request_id: UUID
    demand: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
    previous_id: UUID | None = None


class Draft(Shape):
    answers: dict[str, Answer] = Field(max_length=20)


class Submission(Draft):
    request_id: UUID


class PracticeReference(Shape):
    id: UUID


def resolve(demand: str, *, course: str | None = None, overview: bool = False) -> TrainingPlan | None:
    normalized = unicodedata.normalize("NFKC", demand)
    subject = course_key(course) if course is not None else None
    if subject not in {None, COURSE, NETWORK}:
        return None
    tcp = subject != COURSE and not UNSUPPORTED_COURSE.search(normalized) and TCP_TOPIC.search(normalized)
    if tcp:
        focus = sorted({question.skill for question in (*TCP_BANK, *TCP_SHORT_BANK) if question.skill in normalized})
        return TrainingPlan(title=TCP, course=NETWORK, modules=[TCP], focus=focus, catalog=TCP_CATALOG,
                            **practice_options(normalized, default_count=6))
    if subject == NETWORK or (subject is None and (UNSUPPORTED_COURSE.search(normalized) or
                              re.search(r"计算机网络|计网", normalized))):
        return None
    matches = [(module, tuple(alias for alias in aliases if alias in normalized))
               for module, aliases in zip(MODULES, ALIASES, strict=True)]
    keywords = {alias for _, aliases in matches for alias in aliases}
    modules = [module for module, aliases in matches
               if any(not any(alias != other and alias in other for other in keywords) for alias in aliases)]
    supported = COURSE in normalized or "数据结构与算法" in normalized or "datastructures" in course_key(normalized)
    if overview or (supported and not modules):
        modules = list(MODULES)
    if not modules:
        return None
    focus_text = normalized
    for module in modules:
        if any(skill in module for skill in SKILLS):
            focus_text = focus_text.replace(module, "")
    focus = sorted(skill for skill in SKILLS if skill in focus_text)
    for order in ("前序", "中序", "后序"):
        if order in normalized and f"{order}遍历" not in focus:
            focus.append(f"{order}遍历")
    if "二叉树" in normalized and TREE in modules and "树、二叉树和堆" not in normalized:
        focus.append("二叉树")
    if "遍历" in normalized and TREE in modules and not (set(focus) - {"二叉树"}):
        focus = ["前序遍历", "中序遍历", "后序遍历"]
    title = COURSE if modules == list(MODULES) else "、".join(modules)
    if modules == [TREE] and focus:
        title = "二叉树" if "二叉树" in focus else "、".join(focus)
    default_count = len(MODULES) + 2 if modules == list(MODULES) else 6
    return TrainingPlan(title=title, modules=modules, focus=focus, **practice_options(normalized, default_count=default_count))


def practice_options(normalized: str, *, default_count: int) -> dict:
    count_match = re.search(r"([0-9]{1,4}|[一二两三四五六七八九十])\s*(?:道|题)", normalized)
    count = default_count
    if count_match:
        value = count_match[1]
        count = max(1, min(20, int(value) if value.isdecimal() else {
            "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
        }[value]))
    difficulty = ("应用" if re.search(r"进阶|难题|应用题|提高难度", normalized)
                  else "基础" if re.search(r"基础题|入门|简单", normalized) else None)
    short_only = bool(re.search(r"简答|问答题|主观题|大题", normalized) and not re.search(r"单选|选择|判断|填空|混合", normalized))
    return {"count": count, "difficulty": difficulty, "short_only": short_only}


def generated_plan(course: str, topic: str, modules: list[str], objectives: list[str], learner_focus: str,
                   demand: str) -> TrainingPlan:
    count = max(6, len(modules))
    return TrainingPlan(course=course, title=topic, modules=modules, objectives=objectives, learner_focus=learner_focus,
                        demand=demand[:1000], catalog=GENERATED_CATALOG,
                        **practice_options(unicodedata.normalize("NFKC", demand), default_count=count))


def profile_level(connection: Connection, user_id: UUID, version: int | None, course: str) -> tuple[int | None, str | None]:
    row = connection.execute(text("""
        SELECT p.version, p.snapshot
        FROM learner_profiles l JOIN profile_versions p ON p.user_id = l.user_id
          AND p.version = coalesce(:version, l.current_version)
        WHERE l.user_id = :owner
    """), {"owner": user_id, "version": version}).one_or_none()
    if row is None:
        return None, None
    for item in row.snapshot.get("knowledge_base", []):
        if course_key(item["subject"]) == course_key(course):
            return row.version, item.get("self_reported_level")
    return row.version, None


def recent_training(connection: Connection, user_id: UUID, course: str) -> dict[str, bool]:
    rows = connection.execute(text("""
        SELECT DISTINCT ON (skill_key) skill_key, score = maximum_score AS passed
        FROM learning_attempts
        WHERE user_id = :owner AND first_independent_attempt AND strpos(skill_key, '·') > 0
            AND evaluated_at >= now() - interval '30 days' AND assessment_axis IS NOT NULL
        ORDER BY skill_key, evaluated_at DESC, id DESC
    """), {"owner": user_id}).all()
    canonical_course = course_key(course)
    recent = {}
    for row in rows:
        subject, skill = row.skill_key.split("·", 1)
        if course_key(subject) == canonical_course:
            recent[skill] = row.passed
    return recent


def generated_context(user_id: UUID, plan: TrainingPlan, version: int | None) -> dict:
    with database.get_engine().connect() as connection:
        _, level = profile_level(connection, user_id, version, plan.course)
        recent = recent_training(connection, user_id, plan.course)
    return {"reported_level": level, "topics_to_review": [skill for skill, passed in recent.items() if not passed][:8]}


async def prepare_generated(user_id: UUID, plan: TrainingPlan, *, profile_version: int | None = None) -> list[Question] | None:
    if plan.catalog != GENERATED_CATALOG:
        available, _ = select_questions(plan, {}, set(), random.Random(0), None)
        if available:
            return None
    context = await run_in_threadpool(generated_context, user_id, plan, profile_version)
    return await generate_questions(plan, practice_context=context)


def select_questions(plan: TrainingPlan, recent: dict[str, bool], seen: set[str], rng: random.Random,
                     self_reported: str | None) -> tuple[list[Question], str]:
    bank = TCP_BANK if plan.course == NETWORK else (*BANK, *traversal_questions(rng), *numeric_questions(rng))
    solutions = TCP_SHORT_BANK if plan.course == NETWORK else SHORT_BANK
    candidates = [question for question in bank if question.module in plan.modules]
    if "二叉树" in plan.focus:
        candidates = [question for question in candidates if question.module != TREE or question.skill != "堆"]
    specific = set(plan.focus) - {"二叉树"}
    if specific:
        candidates = [question for question in candidates if question.skill in specific]
    short_questions = [question for question in solutions
                       if question.module in plan.modules and (not specific or question.skill in specific)]
    if plan.short_only:
        candidates = short_questions
    covered_focus = {question.skill for question in candidates if question.skill in specific}
    weak = {skill for skill, passed in recent.items() if not passed}
    weak.intersection_update(question.skill for question in candidates)

    def priority(question: Question) -> tuple:
        desired = plan.difficulty or ("应用" if recent.get(question.skill) or self_reported in {"proficient", "advanced"}
                                      else "基础")
        return (question.skill not in covered_focus, question.skill not in weak, question.family in seen,
                question.difficulty != desired)

    rng.shuffle(candidates)
    candidates.sort(key=priority)
    selected: list[Question] = []
    if len(plan.modules) > 1:
        # Give each requested module one slot before spending the remaining slots on weak points.
        for module in plan.modules:
            item = next((question for question in candidates if question.module == module), None)
            if item:
                selected.append(item)
    else:
        seen_skills: set[str] = set()
        for question in candidates:
            if question.skill not in seen_skills:
                selected.append(question)
                seen_skills.add(question.skill)
    selected.extend(question for question in candidates if question not in selected)
    selected = selected[:plan.count]
    if len(selected) >= 2 and not any(question.kind in FILL_TYPES for question in selected):
        fills = [question for question in candidates if question.kind in FILL_TYPES]
        for question in fills:
            positions = [index for index, item in enumerate(selected) if item.module == question.module]
            if positions:
                index = min(positions, key=lambda i: (selected[i].skill != question.skill,
                                                      selected[i].skill in weak, -i))
                selected[index] = question
                break
    if len(selected) >= 3 and not plan.short_only and plan.difficulty != "基础":
        alternatives = [(index, question) for index, item in enumerate(selected) for question in short_questions
                        if item.module == question.module and item.kind not in FILL_TYPES]
        if alternatives:
            index, question = min(alternatives, key=lambda pair: (
                pair[1].family in seen, selected[pair[0]].skill != pair[1].skill,
                selected[pair[0]].skill in weak and selected[pair[0]].skill != pair[1].skill, -pair[0],
            ))
            selected[index] = question
    for index, question in enumerate(selected):
        if plan.course == NETWORK:
            question = question.model_copy(update={"source_url": TCP_SOURCE})
            selected[index] = question
        if question.kind == "single":
            order = list(range(len(question.options)))
            rng.shuffle(order)
            selected[index] = question.model_copy(update={
                "options": tuple(question.options[i] for i in order),
                "answer": str(order.index(int(question.answer))),
            })
    selected_weak = sorted(weak & {question.skill for question in selected})
    reason = ("近期独立作答显示需要复习" + "、".join(selected_weak) + "，已安排对应练习。" if selected_weak
              else "按训练范围安排代表性题目，并优先选择尚未作答的题族。")
    return selected, reason


def owned_set(connection: Connection, user_id: UUID, set_id: UUID, *, lock: bool = False) -> Row:
    row = connection.execute(text("""
        SELECT * FROM course_practice_sets WHERE id = :id AND user_id = :owner
            AND (history_deleted_at IS NULL OR job_id IS NOT NULL)
    """ + (" FOR UPDATE" if lock else "")), {"id": set_id, "owner": user_id}).one_or_none()
    if row is None:
        raise HTTPException(404, "没有找到这份训练题单。")
    return row


def set_summary(row: Row) -> dict:
    return {"id": row.id, "title": row.plan["title"], "created_at": row.created_at,
            "question_count": len(row.questions), "submitted": row.submission is not None}


def set_view(row: Row) -> dict:
    questions = [Question.model_validate(item) for item in row.questions]
    return {
        **set_summary(row), "course": row.plan.get("course", COURSE), "plan": row.plan,
        "questions": [{**item.model_dump(include={"id", "kind", "prompt", "options", "module", "skill", "difficulty"}),
                       "points": item.points}
                      for item in questions],
        "draft": row.draft, "hints": {item.id: item.hint for item in questions if item.id in row.hints},
        "result": row.submission,
    }


def create_set(connection: Connection, user_id: UUID, request_id: UUID, plan: TrainingPlan, *,
               set_id: UUID | None = None, job_id: UUID | None = None, task_id: UUID | None = None,
               resource_id: UUID | None = None, profile_version: int | None = None,
               avoid: set[str] | None = None, generated_questions: list[Question] | None = None) -> UUID:
    version, level = profile_level(connection, user_id, profile_version, plan.course)
    if generated_questions is not None:
        selected = generated_questions
        reason = "按本轮课程目标生成，题目和参考答案已复核。"
    else:
        recent = recent_training(connection, user_id, plan.course)
        seen = set(connection.execute(text("SELECT family FROM course_practice_families WHERE user_id = :owner"),
                                      {"owner": user_id}).scalars())
        selected, reason = select_questions(plan, recent, seen | (avoid or set()), random.Random(request_id.int), level)
    if not selected:
        raise HTTPException(422, "当前范围暂无通过审校的训练题目。")
    bank = selected if generated_questions is not None else (*TCP_BANK, *TCP_SHORT_BANK) if plan.course == NETWORK else BANK
    available_skills = {item.skill for item in bank if item.module in plan.modules}
    if TREE in plan.modules:
        available_skills.update(("前序遍历", "中序遍历", "后序遍历"))
    if plan.focus:
        available_skills.intersection_update(set(plan.focus) - {"二叉树"} or available_skills - {"堆"})
    stored_plan = {**plan.model_dump(), "reason": reason,
                   "untested_skills": sorted(available_skills - {item.skill for item in selected}),
                   "untested_modules": [module for module in plan.modules if not any(q.module == module for q in selected)]}
    params = {"id": set_id or uuid4(), "owner": user_id, "request": request_id, "job": job_id,
              "task": task_id, "resource": resource_id, "profile": version, "plan": dumps(stored_plan),
              "questions": dumps([question.model_dump() for question in selected])}
    new_id = connection.scalar(text("""
        INSERT INTO course_practice_sets (id, user_id, request_id, job_id, task_id, resource_id, profile_version, plan, questions)
        VALUES (:id, :owner, :request, :job, :task, :resource, :profile, CAST(:plan AS jsonb), CAST(:questions AS jsonb))
        ON CONFLICT (user_id, request_id, (job_id IS NULL)) DO NOTHING RETURNING id
    """), params)
    return new_id or connection.execute(text("""
        SELECT id FROM course_practice_sets WHERE user_id = :owner AND request_id = :request
          AND (job_id IS NULL) = (CAST(:job AS uuid) IS NULL)
    """), params).scalar_one()


@router.post("/sets")
async def start_set(data: SetRequest, account: SignedIn) -> dict:
    existing, plan, avoid = await run_in_threadpool(plan_direct_set, data, account.id)
    if existing is not None:
        return existing
    if plan is None:
        intent = await resolve_topic(data.demand)
        if intent.topic is None:
            return {"clarification": "请告诉我想练哪门课或哪个知识点。", "choices": [COURSE, "二叉树", TCP]}
        topic = intent.topic[:80]
        plan = generated_plan((intent.course or topic)[:80], topic, [topic], [], "", data.demand)
    generated = await prepare_generated(account.id, plan)
    return await run_in_threadpool(save_direct_set, account.id, data.request_id, plan, avoid, generated)


def plan_direct_set(data: SetRequest, user_id: UUID) -> tuple[dict | None, TrainingPlan | None, set[str] | None]:
    with database.get_engine().connect() as connection:
        existing = connection.scalar(text("""
            SELECT id FROM course_practice_sets WHERE user_id = :owner AND request_id = :request AND job_id IS NULL
        """), {"owner": user_id, "request": data.request_id})
        if existing:
            return {"set": set_view(owned_set(connection, user_id, existing))}, None, None
        avoid = None
        if data.previous_id:
            previous = owned_set(connection, user_id, data.previous_id)
            plan = TrainingPlan.model_validate({key: value for key, value in previous.plan.items()
                                                if key in TrainingPlan.model_fields})
            avoid = {item["family"] for item in previous.questions}
            missed = previous.submission["review_skills"] if previous.submission else []
            if missed:
                affected = {item["module"] for item in previous.questions if item["skill"] in missed}
                plan = plan.model_copy(update={
                    "title": "专项复习 · " + "、".join(missed[:3]),
                    "focus": missed, "modules": [module for module in plan.modules if module in affected],
                    "count": min(plan.count, 6),
                })
        else:
            plan = resolve(data.demand)
        return None, plan, avoid


def save_direct_set(user_id: UUID, request_id: UUID, plan: TrainingPlan, avoid: set[str] | None,
                    generated: list[Question] | None) -> dict:
    with database.get_engine().begin() as connection:
        set_id = create_set(connection, user_id, request_id, plan, avoid=avoid, generated_questions=generated)
        return {"set": set_view(owned_set(connection, user_id, set_id))}


@router.get("/sets")
def history(account: SignedIn) -> list[dict]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT * FROM course_practice_sets WHERE user_id = :owner AND history_deleted_at IS NULL
            ORDER BY created_at DESC, id DESC LIMIT 30
        """), {"owner": account.id})
        return [set_summary(row) for row in rows]


@router.get("/sets/{set_id}")
def read_set(set_id: UUID, account: SignedIn) -> dict:
    with database.get_engine().connect() as connection:
        return set_view(owned_set(connection, account.id, set_id))


@router.delete("/sets/{set_id}", status_code=204)
def delete_set(set_id: UUID, account: SignedIn) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            UPDATE course_practice_sets SET history_deleted_at = now()
            WHERE id = :id AND user_id = :owner AND history_deleted_at IS NULL RETURNING id
        """), {"id": set_id, "owner": account.id})
        if deleted is None:
            raise HTTPException(404, "没有找到这份训练题单。")


def check_answers(questions: list[Question], answers: dict[str, str]) -> dict[str, str]:
    by_id = {question.id: question for question in questions}
    cleaned = {}
    for key, answer in answers.items():
        question = by_id.get(key)
        if question is None:
            raise HTTPException(422, "答卷包含不属于本题单的题目。")
        answer = unicodedata.normalize("NFKC", answer).strip()
        if not answer:
            continue
        if question.kind == "short":
            if "[无法辨认]" in answer:
                raise HTTPException(422, "请先核对简答题中标为「无法辨认」的内容，再提交。")
        elif question.kind == "sequence":
            answer = " ".join(part for part in re.split(r"[\s,，、;；]+", answer.upper()) if part)
            if not re.fullmatch(r"[A-Z](?: [A-Z])*", answer):
                raise HTTPException(422, "节点序列请使用单个英文字母，节点之间用空格或逗号分隔。")
        elif question.kind == "integer":
            if not re.fullmatch(r"[+-]?[0-9]+", answer):
                raise HTTPException(422, "数字填空请填写一个整数。")
            answer = str(int(answer))
        elif answer not in {str(index) for index in range(len(question.options))}:
            raise HTTPException(422, "请选择题目中提供的选项。")
        cleaned[key] = answer
    return cleaned


def verify_image_target(user_id: UUID, set_id: UUID, item_id: str) -> None:
    with database.get_engine().connect() as connection:
        row = owned_set(connection, user_id, set_id)
        if row.submission is not None:
            raise HTTPException(409, "这份答卷已经提交。")
        if not any(item["id"] == item_id and item["kind"] == "short" for item in row.questions):
            raise HTTPException(404, "没有找到可用图片作答的简答题。")


@router.post("/sets/{set_id}/items/{item_id}/image")
async def recognize_answer(set_id: UUID, item_id: str, account: SignedIn,
                           image: Annotated[UploadFile, File()]) -> Transcription:
    await run_in_threadpool(verify_image_target, account.id, set_id, item_id)
    return await read_answer_image(image)


@router.put("/sets/{set_id}/draft")
def save_draft(set_id: UUID, data: Draft, account: SignedIn) -> dict:
    with database.get_engine().begin() as connection:
        row = owned_set(connection, account.id, set_id, lock=True)
        if row.submission is not None:
            return set_view(row)
        allowed = {item["id"] for item in row.questions}
        if not data.answers.keys() <= allowed:
            raise HTTPException(422, "草稿包含不属于本题单的题目。")
        connection.execute(text("UPDATE course_practice_sets SET draft = CAST(:draft AS jsonb) WHERE id = :id"),
                           {"id": set_id, "draft": dumps(data.answers)})
        return set_view(owned_set(connection, account.id, set_id))


@router.post("/sets/{set_id}/items/{item_id}/hint")
def reveal_hint(set_id: UUID, item_id: str, account: SignedIn) -> dict:
    with database.get_engine().begin() as connection:
        row = owned_set(connection, account.id, set_id, lock=True)
        question = next((item for item in row.questions if item["id"] == item_id), None)
        if question is None:
            raise HTTPException(404, "没有找到这道题。")
        if row.submission is None and item_id not in row.hints:
            connection.execute(text("UPDATE course_practice_sets SET hints = CAST(:hints AS jsonb) WHERE id = :id"),
                               {"id": set_id, "hints": dumps([*row.hints, item_id])})
        return {"hint": question["hint"], "submitted": row.submission is not None}


def take_family(connection: Connection, user_id: UUID, family: str) -> bool:
    return bool(connection.scalar(text("""
        INSERT INTO course_practice_families (user_id, family) VALUES (:owner, :family)
        ON CONFLICT DO NOTHING RETURNING true
    """), {"owner": user_id, "family": family}))


def score_submission(connection: Connection, row: Row, questions: list[Question], answers: dict[str, str],
                     grades: dict[str, list[dict]]) -> dict:
    course = row.plan.get("course", COURSE)
    catalog = row.plan.get("catalog", CATALOG)
    # Acquire conflicting family keys in the same order across concurrent answer sheets.
    first = {family: take_family(connection, row.user_id, family)
             for family in sorted({question.family for question in questions})}
    results = []
    by_module = defaultdict(lambda: {"correct": 0, "total": 0, "score": 0, "points": 0})
    missed = []
    for question in questions:
        answer = answers.get(question.id)
        criteria = grades.get(question.id, [])
        score = sum(item["score"] for item in criteria) if question.kind == "short" else int(answer == question.answer)
        passed = score == question.points
        if not passed:
            missed.append(question.skill)
        independent = (not question.generated and question.kind != "short" and answer is not None and
                       first[question.family] and question.id not in row.hints)
        module = by_module[question.module]
        module["total"] += 1
        module["correct"] += passed
        module["score"] += score
        module["points"] += question.points
        results.append({"id": question.id, "answer": answer, "correct": question.answer,
                        "passed": passed, "independent": independent, "explanation": question.explanation,
                        "score": score, "points": question.points, "criteria": criteria,
                        "error": question.error if answer is not None and not passed else None,
                        "source": "根据课程目标生成 · 模型复核" if question.generated
                        else "Computer Networking: Principles, Protocols and Practice · TCP" if question.source_url
                        else f"EduPloit 自编题库 · {question.module} · {question.skill}",
                        "source_url": question.source_url})
        if answer is None:
            continue
        payload = {"item_id": question.id, "set_id": str(row.id), "family": question.family,
                   "version": question.version, "skill": question.skill, "difficulty": question.difficulty,
                   "answer": answer, "hinted": question.id in row.hints, "course": course,
                   "skill_id": f"{catalog}:{question.skill}"}
        connection.execute(text("""
            INSERT INTO learning_attempts (
                user_id, task_id, resource_id, request_id, answer_payload, score, maximum_score, skill_key,
                error_tags, rubric_version, assessment_axis, first_independent_attempt, evaluated_at, first_passed_at
            )
            VALUES (:owner, :task, :resource, :request, CAST(:payload AS jsonb), :score, :points, :skill,
                    CAST(:errors AS jsonb), :rubric, :axis, :independent, clock_timestamp(),
                    CASE WHEN :score = :points AND :independent THEN clock_timestamp() END)
        """), {"owner": row.user_id, "task": row.task_id, "resource": row.resource_id,
               "request": uuid5(row.id, question.id), "payload": dumps(payload), "score": score, "points": question.points,
               "skill": f"{course}·{question.skill}", "errors": dumps([] if passed else [question.error]),
               "rubric": "course-practice-generated-v1" if question.generated
               else "course-practice-short-v1" if question.kind == "short" else RUBRIC,
               "axis": "problem_solving" if question.difficulty == "应用" else "concept_understanding",
               "independent": independent})
    return {"score": sum(item["score"] for item in results), "total": sum(item.points for item in questions), "items": results,
            "modules": dict(by_module), "review_skills": list(dict.fromkeys(missed))}


def read_submission_target(set_id: UUID, user_id: UUID) -> Row:
    with database.get_engine().connect() as connection:
        return owned_set(connection, user_id, set_id)


@router.post("/sets/{set_id}/submit")
async def submit(set_id: UUID, data: Submission, account: SignedIn) -> dict:
    row = await run_in_threadpool(read_submission_target, set_id, account.id)
    if row.submission is not None:
        return set_view(row)
    questions = [Question.model_validate(item) for item in row.questions]
    answers = check_answers(questions, data.answers)
    if not answers:
        raise HTTPException(422, "请至少回答一道题再提交。")
    grades = await grade_short_answers(questions, answers)
    return await run_in_threadpool(save_submission, set_id, account.id, data.request_id, questions, answers, grades)


def save_submission(set_id: UUID, user_id: UUID, request_id: UUID, questions: list[Question], answers: dict[str, str],
                    grades: dict[str, list[dict]]) -> dict:
    with database.get_engine().begin() as connection:
        row = owned_set(connection, user_id, set_id, lock=True)
        if row.submission is not None:
            return set_view(row)
        result = score_submission(connection, row, questions, answers, grades)
        connection.execute(text("""
            UPDATE course_practice_sets SET submission = CAST(:result AS jsonb), submission_request_id = :request
            WHERE id = :id
        """), {"id": set_id, "request": request_id, "result": dumps(result)})
        if row.job_id is not None:
            connection.execute(text("""
                INSERT INTO study_resource_completions (bundle_id, user_id, resource_type)
                VALUES (:job, :owner, 'practice') ON CONFLICT (bundle_id, resource_type) DO NOTHING
            """), {"job": row.job_id, "owner": user_id})
        sync_chat_profile(connection, user_id)
        return set_view(owned_set(connection, user_id, set_id))
