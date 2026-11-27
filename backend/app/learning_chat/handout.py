from collections.abc import Sequence
from json import dumps
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, StringConstraints, ValidationError, model_validator

from app.learning_chat.attachments import Material
from app.learning_chat.model import build_messages, complete_chat, select_evidence
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
Prose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=420)]
NodeLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6)]
FileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class TeachingPoint(Shape):
    title: Label
    body: Prose


class FlowFigure(Shape):
    kind: Literal["flow"]
    caption: Prose
    steps: list[TeachingPoint] = Field(min_length=2, max_length=5)


class TreeNode(Shape):
    label: NodeLabel
    left: NodeLabel | None = None
    right: NodeLabel | None = None


class TreeFigure(Shape):
    kind: Literal["tree"]
    caption: Prose
    root: NodeLabel
    nodes: list[TreeNode] = Field(min_length=2, max_length=7)

    @model_validator(mode="after")
    def check_tree(self) -> "TreeFigure":
        nodes = {node.label: node for node in self.nodes}
        if len(nodes) != len(self.nodes):
            raise ValueError("树节点标签必须唯一。")
        pending = [(self.root, 1)]
        visited = set()
        while pending:
            label, level = pending.pop()
            if label in visited or label not in nodes or level > 3:
                raise ValueError("二叉树最多三层，所有子节点必须存在且只属于一个父节点。")
            visited.add(label)
            node = nodes[label]
            pending.extend((child, level + 1) for child in (node.left, node.right) if child is not None)
        if visited != nodes.keys():
            raise ValueError("二叉树的所有节点必须能从根节点到达。")
        return self


class WorkedExample(Shape):
    title: Label
    setup: Prose
    figure: Annotated[FlowFigure | TreeFigure, Field(discriminator="kind")]
    walkthrough: list[TeachingPoint] = Field(min_length=2, max_length=5)


class ComparisonRow(Shape):
    name: Label
    rule: Prose
    example: Prose


class Comparison(Shape):
    title: Label
    rows: list[ComparisonRow] = Field(min_length=2, max_length=4)


class SelfCheck(Shape):
    question: Prose
    answer: Prose
    explanation: Prose


class CourseModule(Shape):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    body: Prose


class Handout(Shape):
    title: Label
    subject: Label
    audience: Label
    minutes: int = Field(ge=1, le=60)
    summary: Prose
    objectives: list[Label] = Field(min_length=2, max_length=4)
    concepts: list[TeachingPoint] = Field(min_length=2, max_length=4)
    example: WorkedExample
    comparison: Comparison
    pitfalls: list[TeachingPoint] = Field(min_length=1, max_length=3)
    self_check: SelfCheck
    source_files: list[FileName] = Field(default_factory=list, max_length=8)
    modules: list[CourseModule] = Field(default_factory=list, max_length=10)

    def conversation_summary(self) -> str:
        rules = "\n".join(f"{row.name}：{row.rule}；例：{row.example}" for row in self.comparison.rows)
        check = f"自测：{self.self_check.question}\n答案：{self.self_check.answer}"
        return f"讲义《{self.title}》\n{self.summary}\n{self.example.title}：{self.example.setup}\n{check}\n{rules}"


HANDOUT_PROMPT = """本轮生成一份供学生独立学习的图文讲义。主题、难度和重点以学生本轮请求为准，
根据对话及参考资料理解指代。讲义用简洁自然的中文，除非学生要求其他语言。只输出符合 JSON Schema 的对象。
所有字段用纯文本，不要输出 Markdown、HTML、图片链接或绘图代码。概念从直观含义讲到可应用规则；
选一个小例子贯穿图示、推演和对照，同一概念或示例结果在各处保持一致。
例图按需要选择有顺序的 flow 或真正的二叉树 tree。flow 的每个节点描述一个短动作或状态变化；
tree 用唯一简短标签、左孩子和右孩子记录最多三层的具体树，空孩子写 null。
对照表中的 rows 比较同一主题下容易混淆的方案、状态或条件，每项都给规则和具体实例。
自测换一个条件或数据，答案给出能核查的依据。参考资料只能使用实际看到的片段。
source_files 填写确实采用过的原始文件名，缺少相关资料时留空并基于一般课程知识说明。"""


async def generate_handout(
    question: str, history: Sequence[tuple[str, str]], materials: Sequence[Material],
) -> Handout:
    schema = dumps(Handout.model_json_schema(), ensure_ascii=False)
    instructions = f"{HANDOUT_PROMPT}\nmodules 留空。\nJSON Schema：\n{schema}"
    messages, use_vision = build_messages("tutor", question, history, materials, additional_instructions=instructions)
    raw = await complete_chat(messages, use_vision=use_vision, max_tokens=4600)
    lines = raw.splitlines()
    if len(lines) >= 3 and lines[0].strip().lower() in {"```json", "```"} and lines[-1].strip() == "```":
        raw = "\n".join(lines[1:-1])
    try:
        handout = Handout.model_validate_json(raw)
    except ValidationError as error:
        raise HTTPException(502, "讲义结构未通过检查，主题和附件已保留，可以重试。") from error
    references, images = select_evidence(materials)
    allowed = {reference["file"] for reference in references} | {name for name, _ in images}
    handout.source_files = list(dict.fromkeys(name for name in handout.source_files if name in allowed))
    return handout


async def generate_course_handout(brief: str, course_outline: Sequence[str]) -> Handout:
    instructions = (
        "若 course_outline 非空，这是整门课导览。modules 逐项覆盖目录，每个 title 照抄该目录标题，"
        "body 用一两句解释内容和它在整门课中的作用。核心概念提炼贯穿课程的概念。"
        "若 course_outline 为空，modules 留空，按当前知识点生成讲义。source_files 留空。"
        "图示、短例子和自测使用紧凑的描述。"
    )
    handout = await request_json(
        f"{HANDOUT_PROMPT}\n{instructions}", {"brief": brief, "course_outline": list(course_outline)},
        Handout, 3900, timeout_seconds=35, stream=True,
    )
    if course_outline:
        by_title = {module.title: module for module in handout.modules}
        if len(handout.modules) != len(course_outline) or by_title.keys() != set(course_outline):
            raise HTTPException(502, "讲义未覆盖完整课程目录，可以重试。")
        handout.modules = [by_title[title] for title in course_outline]
    else:
        handout.modules = []
    handout.source_files = []
    return handout
