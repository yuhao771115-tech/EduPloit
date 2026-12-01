import asyncio
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection
from starlette.concurrency import run_in_threadpool

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json


router = APIRouter(prefix="/api/profile-demo/knowledge-graphs", tags=["knowledge-graphs"])
SignedIn = Annotated[Account, Depends(require_account)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
RelationKind = Literal["prerequisite", "contains", "compare"]
Assessment = Literal["unknown", "demonstrated", "needs_review"]
GRAPH_GOAL_LIMIT = 600


class Source(Shape):
    id: Identifier
    title: str
    excerpt: str


class ConceptDetails(Shape):
    definition: str
    key_points: list[str]
    example: str


class Concept(Shape):
    id: Identifier
    name: str
    aliases: list[str]
    summary: str
    skill_key: str | None = None
    source_ids: list[Identifier] = Field(default_factory=list)
    details: ConceptDetails | None = None


class Relation(Shape):
    source: Identifier
    target: Identifier
    kind: RelationKind
    reason: str
    source_ids: list[Identifier] = Field(default_factory=list)


class Graph(Shape):
    title: str
    subject: str
    version: str
    nodes: list[Concept] = Field(min_length=1)
    sources: list[Source]
    relations: list[Relation]
    root_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_catalog_references(self) -> "Graph":
        nodes = {node.id for node in self.nodes}
        sources = {source.id for source in self.sources}
        if len(nodes) != len(self.nodes) or len(sources) != len(self.sources):
            raise ValueError("知识点和资料的标识必须唯一。")
        if self.root_id is not None and self.root_id not in nodes:
            raise ValueError("图谱的中心知识点必须存在。")
        if any(not set(item.source_ids) <= sources for item in (*self.nodes, *self.relations)):
            raise ValueError("知识图谱包含缺失的资料引用。")

        keys = set()
        directed = {"prerequisite": TopologicalSorter(), "contains": TopologicalSorter()}
        for relation in self.relations:
            endpoints = (relation.source, relation.target)
            if relation.source == relation.target or not set(endpoints) <= nodes:
                raise ValueError("关系端点必须是两个有效的不同知识点。")
            if relation.kind == "compare":
                endpoints = tuple(sorted(endpoints))
            key = (relation.kind, *endpoints)
            if key in keys:
                raise ValueError("知识图谱包含重复关系。")
            keys.add(key)
            if relation.kind in directed:
                directed[relation.kind].add(relation.target, relation.source)
        for view in directed.values():
            try:
                view.prepare()
            except CycleError as error:
                raise ValueError("先修或包含关系形成了循环。") from error
        return self


CATALOG = Graph.model_validate_json(Path(__file__).with_name("knowledge_graph_catalog.json").read_text(encoding="utf-8"))
CONCEPTS = {node.id: node for node in CATALOG.nodes}
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
Explanation = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=280)]


class CreateView(Shape):
    request_id: UUID
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=GRAPH_GOAL_LIMIT)]


class GraphView(Graph):
    focus_ids: list[Identifier]
    recommended_ids: list[Identifier]
    assessments: dict[Identifier, Assessment]


class SavedView(Shape):
    id: UUID
    goal: str
    graph: GraphView


class ViewSummary(Shape):
    id: UUID
    goal: str
    title: str
    created_at: datetime | None


class DraftConcept(Shape):
    id: Identifier
    name: Title
    parent_id: Identifier | None
    parent_reason: Explanation | None
    definition: Explanation
    key_points: list[Explanation] = Field(min_length=2, max_length=4)
    example: Explanation


class DraftRelation(Shape):
    source: Identifier
    target: Identifier
    kind: Literal["prerequisite", "compare"]
    reason: Explanation


class GraphDraft(Shape):
    title: Title
    root_id: Identifier
    nodes: list[DraftConcept] = Field(min_length=3, max_length=14)
    related: list[DraftRelation] = Field(max_length=8)

    @model_validator(mode="after")
    def check_structure(self) -> "GraphDraft":
        if len({node.name.casefold() for node in self.nodes}) != len(self.nodes):
            raise ValueError("知识点名称不可重复。")
        names = {node.id: node for node in self.nodes}
        for node in self.nodes:
            if node.id == self.root_id:
                if node.parent_id is not None or node.parent_reason is not None:
                    raise ValueError("中心节点的父节点和从属理由必须为空。")
                continue
            if not node.parent_id or not node.parent_reason:
                raise ValueError("其他节点需要有效的父节点和从属理由。")
            ancestor = node.parent_id
            for _ in range(3):
                if ancestor == self.root_id:
                    break
                parent = names.get(ancestor)
                ancestor = parent.parent_id if parent else None
            else:
                raise ValueError("所有知识点都应在中心节点的三个层级以内，层级不可成环。")
        self.to_view()
        return self

    def to_view(self) -> GraphView:
        nodes = [Concept(id=node.id, name=node.name, aliases=[], summary=node.definition,
                         details=ConceptDetails(definition=node.definition, key_points=node.key_points, example=node.example))
                 for node in self.nodes]
        hierarchy = [Relation(source=node.parent_id, target=node.id, kind="contains", reason=node.parent_reason)
                     for node in self.nodes if node.parent_id and node.parent_reason]
        node_ids = {node.id for node in nodes}
        related = [Relation.model_validate(item.model_dump()) for item in self.related
                   if item.source != item.target and {item.source, item.target} <= node_ids]
        return GraphView(
            title=self.title, subject=self.title, version="generated-v1", root_id=self.root_id, nodes=nodes, sources=[],
            relations=[*hierarchy, *related],
            focus_ids=[], recommended_ids=[], assessments={},
        )


GRAPH_PROMPT = (
    "依据 goal 的学习主题、目的和范围编写知识图谱，使用用户的语言。中心节点概括主题，分支按知识类别组织。"
    "整门课程或领域入门请求先划分主要模块，再把代表性知识点挂在对应模块之下。"
    "这类请求默认让至少两个主要模块各有可展开的细分节点，不要把所有知识点并列放在中心下。"
    "单个知识点、指定范围或明确要求浅层图时，聚焦该范围并遵循用户要求。"
    "每个节点使用短名称和唯一英文标识，提供一句定义、两条简明要点和一句具体例子。"
    "中心节点的 parent_id 与 parent_reason 均为 null；其他节点指向上一级，并简述从属理由。"
    "related 只记录有必要的先修或对比关系，可以留空。两端必须是 nodes 中存在的两个不同 id。"
    "先修由基础指向后续知识，对比每对节点只保留一条。"
    "正文使用纯文本，不编造出处。只输出符合结构的 JSON。"
)


async def generate_graph(goal: str) -> GraphView:
    payload = {"goal": goal}
    try:
        async with asyncio.timeout(65):
            try:
                draft = await request_json(
                    GRAPH_PROMPT + "课程概览通常用 9 至 12 个节点，专题可用更少节点。用短句说明每项内容。",
                    payload, GraphDraft, 3000, timeout_seconds=24, stream=True,
                )
            except HTTPException as error:
                if error.status_code != 504:
                    raise
                draft = await request_json(
                    GRAPH_PROMPT + "聚焦同一学习目标的 4 至 6 个核心节点。课程概览优先保留两层结构，说明用短句。",
                    payload, GraphDraft, 1600, timeout_seconds=22, stream=True,
                )
    except (TimeoutError, HTTPException) as error:
        if isinstance(error, HTTPException) and error.status_code != 504:
            raise
        raise HTTPException(504, "图谱生成超时，学习需求已保留，可以重试。") from error
    return draft.to_view()


def read_assessments(user_id: UUID) -> dict[str, Assessment]:
    skills = [node.skill_key for node in CATALOG.nodes if node.skill_key]
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT DISTINCT ON (skill_key) skill_key, score = maximum_score AS demonstrated
            FROM learning_attempts
            WHERE user_id = :user_id AND skill_key = ANY(:skills) AND first_independent_attempt
              AND evaluated_at IS NOT NULL AND rubric_version IS NOT NULL AND maximum_score > 0
            ORDER BY skill_key, evaluated_at DESC, id DESC
        """), {"user_id": user_id, "skills": skills})
        outcomes = {row.skill_key: row.demonstrated for row in rows}
    return {
        node.id: (
            "unknown" if node.skill_key not in outcomes else
            "demonstrated" if outcomes[node.skill_key] else "needs_review"
        ) for node in CATALOG.nodes
    }


def recommend(focus: list[str], relations: list[Relation], assessments: dict[str, Assessment]) -> set[str]:
    ready = set()
    visited = set()
    pending = list(focus)
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        prerequisites = [item.source for item in relations if item.kind == "prerequisite"
                         and item.target == current and assessments.get(item.source) != "demonstrated"]
        if prerequisites:
            pending.extend(prerequisites)
        else:
            ready.add(current)
    return ready


def build_view(focus: list[str], assessments: dict[str, Assessment]) -> GraphView:
    selected = set(focus) if focus and CATALOG.root_id not in focus else set(CONCEPTS)
    for relation in CATALOG.relations:
        if relation.kind == "compare" and {relation.source, relation.target}.intersection(focus):
            selected.update((relation.source, relation.target))
        if relation.kind == "contains" and relation.source in focus:
            selected.add(relation.target)
    pending = list(selected)
    while pending:
        current = pending.pop()
        for relation in CATALOG.relations:
            if relation.kind != "compare" and relation.target == current and relation.source not in selected:
                selected.add(relation.source)
                pending.append(relation.source)

    nodes = [node for node in CATALOG.nodes if node.id in selected]
    relations = [item for item in CATALOG.relations if {item.source, item.target} <= selected]
    used_sources = {source_id for item in (*nodes, *relations) for source_id in item.source_ids}
    ready = recommend(focus, relations, assessments)
    return GraphView(
        title=CATALOG.title, subject=CATALOG.subject, version=CATALOG.version, root_id=CATALOG.root_id,
        nodes=nodes, relations=relations,
        sources=[item for item in CATALOG.sources if item.id in used_sources], focus_ids=focus,
        recommended_ids=[node.id for node in nodes if node.id in ready],
        assessments={node.id: assessments.get(node.id, "unknown") for node in nodes},
    )


def saved(row) -> SavedView:
    return SavedView(id=row.id, goal=row.goal, graph=GraphView.model_validate(row.content))


def find_request(connection: Connection, user_id: UUID, data: CreateView) -> SavedView | None:
    row = connection.execute(text("""
        SELECT id, goal, content FROM knowledge_graph_views WHERE user_id = :user_id AND request_id = :request_id
    """), {"user_id": user_id, "request_id": data.request_id}).one_or_none()
    if row is None:
        return None
    if row.goal != data.goal:
        raise HTTPException(409, "这次请求已用于另一个学习目标。")
    return saved(row)


def previous_view(user_id: UUID, data: CreateView) -> SavedView | None:
    with database.get_engine().connect() as connection:
        return find_request(connection, user_id, data)


def store_view(user_id: UUID, data: CreateView, graph: GraphView) -> SavedView:
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            INSERT INTO knowledge_graph_views (user_id, request_id, goal, content)
            VALUES (:user_id, :request_id, :goal, CAST(:content AS jsonb))
            ON CONFLICT (user_id, request_id) DO NOTHING RETURNING id, goal, content
        """), {"user_id": user_id, **data.model_dump(), "content": graph.model_dump_json()}).one_or_none()
        if row is None:
            existing = find_request(connection, user_id, data)
            if existing is None:
                raise HTTPException(409, "图谱生成记录已更新，请重试。")
            return existing
    return saved(row)


@router.get("/catalog")
def overview(account: SignedIn) -> GraphView:
    return build_view([], read_assessments(account.id))


@router.get("/views")
def list_views(account: SignedIn) -> list[ViewSummary]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT id, goal, coalesce(nullif(content ->> 'title', ''), goal) AS title, created_at
            FROM knowledge_graph_views WHERE user_id = :user_id
            ORDER BY created_at DESC NULLS LAST, id DESC
        """), {"user_id": account.id}).mappings()
        return [ViewSummary.model_validate(row) for row in rows]


@router.post("/views", status_code=201)
async def create_view(data: CreateView, account: SignedIn) -> SavedView:
    existing = await run_in_threadpool(previous_view, account.id, data)
    if existing is not None:
        return existing
    graph = await generate_graph(data.goal)
    return await run_in_threadpool(store_view, account.id, data, graph)


@router.get("/views/{view_id}")
def read_view(view_id: UUID, account: SignedIn) -> SavedView:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT id, goal, content FROM knowledge_graph_views WHERE user_id = :user_id AND id = :id
        """), {"user_id": account.id, "id": view_id}).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这份知识图谱。")
    return saved(row)


@router.delete("/views/{view_id}", status_code=204)
def delete_view(view_id: UUID, account: SignedIn) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            DELETE FROM knowledge_graph_views WHERE id = :id AND user_id = :user_id RETURNING id
        """), {"id": view_id, "user_id": account.id})
        if deleted is None:
            raise HTTPException(404, "未找到这份知识图谱。")
