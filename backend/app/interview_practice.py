from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import Field, StringConstraints
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app import database
from app.job_interview import INPUT_GUIDANCE, Note, QuestionText, Short, SignedIn, redact_resume_contacts, resume_text
from app.learning_chat.attachments import MAX_FILE_BYTES
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json


router = APIRouter(prefix="/api/profile-demo/job-interview/practice", tags=["interview-practice"])
COMPANIES = {
    "bytedance": ("字节跳动", "字节", "ByteDance"),
    "microsoft": ("微软", "Microsoft"),
    "amazon": ("亚马逊", "Amazon", "AWS"),
    "google": ("谷歌", "Google"),
}
SOFTWARE_ROLES = ("后端", "后台", "服务端", "软件", "开发工程师", "程序员", "backend", "software", "sde", "swe", "developer", "开发实习")


class PracticeQuestion(Shape):
    category: Annotated[Short, Field(min_length=1)]
    question: QuestionText
    guide: Note


class GeneratedPractice(Shape):
    position: Annotated[Short, Field(min_length=1)]
    questions: list[PracticeQuestion] = Field(min_length=3, max_length=5)


class SourcedQuestion(PracticeQuestion):
    company: str
    role: str
    year: int | None
    source_kind: Literal["reported", "official"]
    source_url: str


class PracticeSet(Shape):
    position: str
    company: str
    bank: list[SourcedQuestion]
    questions: list[PracticeQuestion]
    notice: str = ""
    truncated: bool = False


def bank_questions(company: str, position: str) -> list[SourcedQuestion]:
    key = next((key for key, aliases in COMPANIES.items() if company.casefold() in {alias.casefold() for alias in aliases}), None)
    if key is None or not any(role in position.casefold() for role in SOFTWARE_ROLES):
        return []
    with database.get_engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT role, year, source_kind, category, question, guide, source_url
            FROM interview_practice_questions WHERE company = :company
            ORDER BY CASE WHEN source_kind = 'reported' THEN 0 ELSE 1 END, year DESC NULLS LAST, id
            LIMIT 4
        """), {"company": key}).mappings()
        return [SourcedQuestion(company=COMPANIES[key][0], **row) for row in rows]


@router.post("/sets", response_model=PracticeSet)
async def create_practice_set(
    account: SignedIn,
    position: Annotated[Short, Form()] = "",
    company: Annotated[Short, Form()] = "",
    experience: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000), Form()] = "",
    file: UploadFile | None = File(None),
) -> PracticeSet:
    resume, truncated = "", False
    if file is not None:
        try:
            raw = await file.read(MAX_FILE_BYTES + 1)
            if not raw or len(raw) > MAX_FILE_BYTES:
                raise HTTPException(422, "简历为空或超过 8 MB。")
            _, resume, truncated = await run_in_threadpool(resume_text, file.filename or "", raw)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        finally:
            await file.close()
        if not resume:
            raise HTTPException(422, "没有读到正文，请上传可选中文字的 PDF、DOCX 或 UTF-8 TXT。")
    if not (position or experience or resume):
        raise HTTPException(422, "请输入目标职业，或导入一份简历。")

    bank = await run_in_threadpool(bank_questions, company, position)
    try:
        generated = await request_json(
            "你是求职面试陪练。为用户拟 3 到 5 道中文模拟题，覆盖岗位基础、项目或情景题和行为题。"
            "有简历时至少一道题追问其中可见的真实经历；不要虚构用户背景或臆测现雇主。"
            "未指定岗位时依据材料给出适合练习的岗位方向；材料不足时使用通用求职面试。"
            "每道题给一段可操作的回答思路，使用相应岗位的术语，避免重复已匹配的题。所有生成题都是模拟题，不宣称来自任何企业。"
            "不要引用个人联系方式或姓名。" + INPUT_GUIDANCE,
            {"position": position, "company": company, "resume_excerpt": redact_resume_contacts(resume),
             "experience": redact_resume_contacts(experience), "bank_questions": [item.question for item in bank]},
            GeneratedPractice, 2100, timeout_seconds=35, stream=True,
        )
    except HTTPException as error:
        if not bank or error.status_code < 500:
            raise
        return PracticeSet(position=position, company=company, bank=bank, questions=[], truncated=truncated,
                           notice="模拟题暂未生成，可以先练习已匹配的题库题。")

    actual_position = position or generated.position
    if company and not position:
        bank = await run_in_threadpool(bank_questions, company, actual_position)
    notice = "当前题库没有匹配该企业和岗位的题，已生成模拟题供练习。" if company and not bank else ""
    return PracticeSet(position=actual_position, company=company, bank=bank, questions=generated.questions,
                       truncated=truncated, notice=notice)
