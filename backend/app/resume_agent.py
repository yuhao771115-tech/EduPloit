from functools import lru_cache
from io import BytesIO
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
import pypdfium2 as pdfium
from pydantic import Field, StringConstraints
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app import database
from app.job_interview import INPUT_GUIDANCE, Note, Short, SignedIn, redact_resume_contacts, resume_text
from app.learning_chat.attachments import MAX_FILE_BYTES, PDF_LOCK
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json
from app.resume_pdf import ResumeDesign, render_resume


router = APIRouter(prefix="/api/profile-demo/job-interview/resume-agent", tags=["resume-agent"])
Section = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2200)]
TemplateId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,39}$")]


class ResumeDraft(Shape):
    template: TemplateId
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    position: Short = ""
    email: Short = ""
    phone: Short = ""
    city: Short = ""
    summary: Section = ""
    education: Section = ""
    experience: Section = ""
    projects: Section = ""
    research: Section = ""
    skills: Section = ""
    awards: Section = ""


class ResumeSuggestion(Shape):
    section: Annotated[Short, Field(min_length=1)]
    priority: Literal["优先修改", "建议优化"]
    evidence: Note
    advice: Note
    example: Note | Literal[""] = ""


class ResumeReview(Shape):
    summary: Note
    strengths: list[Note] = Field(max_length=4)
    suggestions: list[ResumeSuggestion] = Field(min_length=1, max_length=6)


class ResumeAnalysis(ResumeReview):
    filename: str
    truncated: bool


class TemplateSummary(Shape):
    id: TemplateId
    name: str
    description: str
    source_url: str | None
    design: ResumeDesign


@router.get("/templates", response_model=list[TemplateSummary])
def templates(account: SignedIn) -> list[TemplateSummary]:
    with database.get_engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT id, name, description, source_url, design FROM resume_templates ORDER BY sort_order, id
        """)).mappings()
        return [TemplateSummary.model_validate(row) for row in rows]


def template_design(template_id: str) -> ResumeDesign:
    with database.get_engine().connect() as conn:
        design = conn.scalar(text("SELECT design FROM resume_templates WHERE id = :id"), {"id": template_id})
    if design is None:
        raise HTTPException(404, "此简历模板不可用，请重新选择。")
    return ResumeDesign(**design)


@lru_cache(maxsize=16)
def sample_preview(design: ResumeDesign) -> bytes:
    structured = design.decoration in {"scholar", "banner", "portfolio"}
    if structured:
        sections = [
            ("教育经历", "示例大学｜计算机科学与技术（本科）｜2023.09 至今\n"
             "- 核心课程：数据结构、计算机网络、数据库系统"),
            ("实习与工作经历", "示例软件工作室｜后端开发实习生｜2025.07 - 2025.09\n"
             "- 主要贡献：梳理接口错误场景，补充回归测试并跟踪修复。"),
            ("项目经历", "校园图书检索与借阅平台｜后端负责人\n"
             "- 项目介绍：面向校内读者提供图书检索、库存查询与预约服务。\n"
             "- 主要贡献：设计检索接口、分页策略和借阅状态校验流程。\n"
             "- 验证结果：补充筛选、重复预约和库存不足的集成测试。\n"
             "实验课程进度看板｜项目成员\n"
             "- 主要贡献：汇总实验提交状态，编写查询接口与数据导出功能。"),
            ("科研经历", "校园能耗监测与异常识别｜课题助理\n"
             "- 负责工作：整理时序观测数据，复核缺失记录与异常样本。"),
            ("专业技能", "Python、FastAPI、PostgreSQL、SQL、Git"),
            ("证书与荣誉", "- 示例大学程序设计竞赛二等奖\n- 示例大学优秀课程项目奖"),
        ]
    else:
        sections = [
            ("个人简介", "计算机专业本科生，参与开发校园服务工具，熟悉 Python 与 SQL。"),
            ("教育经历", "示例大学 · 计算机科学与技术 · 本科\n2023.09 - 2027.06"),
            ("项目经历", "校园图书查询工具\n负责查询接口与分页功能，编写集成测试验证筛选结果。"),
            ("专业技能", "Python、FastAPI、SQL、Git"),
        ]
    pdf = render_resume(design, "林晓晴", "后端开发实习生", ["138 0000 0000", "demo@example.com", "杭州"], sections)
    output = BytesIO()
    with PDF_LOCK, pdfium.PdfDocument(pdf) as document:
        page = document[0]
        bitmap = page.render(scale=1.15)
        try:
            bitmap.to_pil().save(output, format="PNG")
        finally:
            bitmap.close()
            page.close()
    return output.getvalue()


@router.get("/templates/{template_id}/preview", response_class=Response,
            responses={200: {"content": {"image/png": {}}}})
def preview_template(template_id: TemplateId, account: SignedIn) -> Response:
    return Response(sample_preview(template_design(template_id)), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=3600"})


@router.post("/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def export_pdf(draft: ResumeDraft, account: SignedIn) -> Response:
    sections = [
        ("个人简介", draft.summary), ("教育经历", draft.education), ("实习与工作经历", draft.experience),
        ("项目经历", draft.projects), ("科研经历", draft.research), ("专业技能", draft.skills), ("证书与荣誉", draft.awards),
    ]
    if not any(content for _, content in sections):
        raise HTTPException(422, "请至少填写一项简历正文。")
    contacts = [value for value in (draft.phone, draft.email, draft.city) if value]
    pdf = render_resume(template_design(draft.template), draft.name, draft.position, contacts, sections)
    filename = quote(draft.name + "-简历.pdf", safe="")
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=resume.pdf; filename*=UTF-8''{filename}",
        "Cache-Control": "no-store",
    })


@router.post("/analysis", response_model=ResumeAnalysis)
async def analyze_resume(account: SignedIn, file: UploadFile = File(...), position: Annotated[Short, Form()] = "") -> ResumeAnalysis:
    try:
        raw = await file.read(MAX_FILE_BYTES + 1)
        if not raw or len(raw) > MAX_FILE_BYTES:
            raise HTTPException(422, "简历为空或超过 8 MB。")
        name, content, truncated = await run_in_threadpool(resume_text, file.filename or "", raw)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    finally:
        await file.close()
    if not content:
        raise HTTPException(422, "没有读到简历正文，请上传可选中文字的 PDF、DOCX 或 UTF-8 TXT。")
    review = await request_json(
        "你是大学生求职简历编辑。基于可提取的正文评估信息结构、表述清晰度、经历与成果证据。"
        "有明确目标岗位时补充岗位匹配建议，未填写则做通用建议。指出确实存在的优点，按影响排序给出可执行的修改建议。"
        "evidence 填对应原文短摘录，确实缺失时简洁说明缺失内容。example 是可选改写示例，缺少支撑事实时留空或用方括号标明待填写项。"
        "不得编造数字、成绩、技能和经历，不评价姓名、性别、年龄或其他个人属性，禁止凭提取文本推断原文件的视觉版式。"
        "如果资料仅为节选，避免断言完整文件缺少某项。" + INPUT_GUIDANCE,
        {"resume": redact_resume_contacts(content), "target_position": position, "truncated": truncated},
        ResumeReview, 2000, timeout_seconds=35, stream=True,
    )
    return ResumeAnalysis(filename=name, truncated=truncated, **review.model_dump())
