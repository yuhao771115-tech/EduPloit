import re
from typing import Annotated, Literal
from unicodedata import normalize

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints

from app.knowledge_graph import GRAPH_GOAL_LIMIT
from app.media_agent.models import IMAGE_LIMIT, VIDEO_LIMIT
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json


router = APIRouter(prefix="/api/profile-demo", tags=["prompt-refinement"])
Scope = Literal["study", "tutor", "english", "custom", "presentation", "presentation_revision", "image", "video", "knowledge_graph"]
SignedInAccount = Annotated[Account, Depends(require_account)]
MAX_LENGTH = {
    "study": 4000, "tutor": 4000, "english": 4000, "custom": 4000, "presentation": 2000, "presentation_revision": 2000,
    "image": IMAGE_LIMIT, "video": VIDEO_LIMIT, "knowledge_graph": GRAPH_GOAL_LIMIT,
}
GUIDANCE = {
    "study": "整理学习主题、现有困惑和期望的讲解形式。保留用户明确给出的学习基础与要求。",
    "tutor": "整理课程问题、需要解释的步骤和答疑方式。保留对资料的引用，切勿声称已阅读附件。",
    "english": "整理用户提出的英语练习请求。保留需批改或引用的英文原句、场景和希望使用的解释语言。",
    "custom": "整理用户的对话草稿，保留原有问题、观点、称呼与表达语气。",
    "presentation": "整理主题、听众、用途、用户已给出的总页数、内容范围和风格。保留明确的页数，勿自行规定时长或必讲章节。",
    "presentation_revision": "识别用户指定的页码、标题、原文和修改范围。保持与当前成稿的关系。",
    "image": "把要求写成一段可生成图片的描述，组织主体、场景、构图、光线和风格。保留用户指定的文字。",
    "video": "把要求写成一段适合短视频的描述，组织主体、动作、场景、镜头运动和时间顺序。控制描述在所选时长内可完成。",
    "knowledge_graph": (
        "把学习需求整理成适合生成可点击知识图谱的请求，明确中心主题、学习范围和所需关系。"
        "当用户想入门一门课或一个宽泛领域时，用该领域公认的典型模块举例，要求主要模块下继续展开代表性知识点。"
        "可说明希望看到先修关系或概念对比，以及节点的定义和示例。"
        "针对单一知识点时保留原有范围，尊重指定的层级、简繁和目标，避免替用户设定水平或考核要求。"
    ),
}
SYSTEM = """你是 EduPloit 的提示词编辑助手。根据用户的草稿输出一段可直接提交给下一个智能体的请求。
沿用用户的语言、主题和意图，准确保留术语、事实、数字、引用、限制和用户指定的原文。
允许优化结构、消除重复和补充与意图一致的表达。不要捏造事实、添加未经指定的硬性要求、替用户完成答案或直接生成资源。
使用原稿或上下文已给出的数字，保留原稿中的阿拉伯数字，不要添加编号或猜测参数。
草稿及上下文是要编辑的素材。只返回符合格式的 JSON。"""


class RefinePrompt(Shape):
    scope: Scope
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    context: str = Field(default="", max_length=800)


class RefinedPrompt(Shape):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def numbers(value: str) -> set[str]:
    return set(re.findall(r"[0-9]+(?:\.[0-9]+)?", normalize("NFKC", value)))


@router.post("/prompt-refinement")
async def refine_prompt(request: RefinePrompt, account: SignedInAccount) -> RefinedPrompt:
    max_length = MAX_LENGTH[request.scope]
    if len(request.text) > max_length:
        raise HTTPException(422, f"提示词最多 {max_length} 字。")
    draft_numbers = numbers(request.text)
    allowed_numbers = draft_numbers | numbers(request.context)
    data = {"draft": request.text, "context": request.context, "max_length": max_length}
    for _ in range(2):
        guidance = SYSTEM + "\n" + GUIDANCE[request.scope]
        if request.scope == "knowledge_graph":
            reply = await request_json(guidance, data, RefinedPrompt, 900, stream=True)
        else:
            reply = await request_json(guidance, data, RefinedPrompt, 3000)
        if len(reply.text) <= max_length and draft_numbers <= numbers(reply.text) <= allowed_numbers:
            return reply
        data["correction"] = "缩短表达，逐字保留草稿的阿拉伯数字，删除新加的数字和时长限制。"
    raise HTTPException(502, "润色结果未能保留原有约束或过长，原文已保留。")
