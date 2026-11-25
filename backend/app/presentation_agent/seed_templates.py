"""Import the five EduPloit reference decks and index their design descriptions."""

import argparse
import asyncio
import hashlib
import json
import os
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from sqlalchemy import text

from app import database
from app.presentation_agent.template_library import cover_path, embed_styles
from app.presentation_agent.template_types import TemplateStyle
from app.settings import get_settings


TEMPLATES = [
    dict(
        slug="minimal", name="简约风", tagline="暖白、橄榄绿与大留白",
        description="简约风、极简风。暖白底、橄榄绿点缀、自然柔光的图书馆照片、细分隔线和充分留白。"
                    "适用于论文答辩、课程汇报、学术交流、阅读报告、个人学习总结。"
                    "视觉安静克制，标题和正文清晰，浅色背景，去掉过多装饰。正文为编辑式横排，柱状图简洁。",
        cover_layout="split", agenda_layout="editorial", body_layout="editorial", chart_type="column",
        background="#F7F5EF", foreground="#1B211D", muted="#505A50", accent="#485F3D",
        divider="#CBD1C3", panel="#EBEFE5", cover_background="#F7F5EF", cover_foreground="#1B211D",
        cover_accent="#485F3D", emphasis_background="#2D3F31", emphasis_foreground="#F7F5EF", emphasis_accent="#C8D7BE",
    ),
    dict(
        slug="tech", name="科技风", tagline="深海军蓝与青蓝光纤",
        description="科技风、未来感、数字感。深海军蓝和夜色背景，青蓝光纤网络插图、发光青色强调线、冷色高对比。"
                    "适用于人工智能、产品 Demo、软件架构、算法原理、数字化平台、技术路线和技术竞赛路演。"
                    "适合用户提出深色蓝底、硬核技术、蓝色数据可视化、系统架构或测试结果等需求。正文采用横向步骤或对比，青色折线图。",
        cover_layout="image", agenda_layout="rows", body_layout="rail", chart_type="line",
        background="#081322", foreground="#F0F7FF", muted="#A9BDD6", accent="#61DDF8",
        divider="#2B455F", panel="#132843", cover_background="#081322", cover_foreground="#F0F7FF",
        cover_accent="#61DDF8", emphasis_background="#11264B", emphasis_foreground="#F0F7FF", emphasis_accent="#61DDF8",
    ),
    dict(
        slug="business", name="商务风", tagline="钢蓝、铜色与建筑摄影",
        description="商务风、企业风、商业方案。钢蓝、白底、低饱和铜色、现代办公楼摄影、整齐的分栏和正式视觉。"
                    "适用于给管理团队汇报、商业计划、投资人路演、创业融资、预算、策略、企业项目评审和经营分析。"
                    "正文采用深蓝标题区与浅底信息区，数据用钢蓝柱状图。",
        cover_layout="split", agenda_layout="columns", body_layout="split", chart_type="column",
        background="#F3F5F7", foreground="#182C3E", muted="#516274", accent="#A95D34",
        divider="#D2D9E0", panel="#FFFFFF", cover_background="#183248", cover_foreground="#FFFFFF",
        cover_accent="#EFBC94", emphasis_background="#183248", emphasis_foreground="#FFFFFF", emphasis_accent="#EFBC94",
    ),
    dict(
        slug="creative", name="创意风", tagline="紫黄撞色与书页拼贴",
        description="创意风、拼贴风、年轻有活力。高饱和紫色与奶油黄撞色、手工纸书页、错落目录、"
                    "大字与大胆色带。适用于校园活动招新、创意策划、作品集、设计课堂、互动分享和学生社团展示。"
                    "视觉活泼有趣，正文使用跨页色带与可编辑分栏，图表以紫色为主。",
        cover_layout="stacked", agenda_layout="stairs", body_layout="band", chart_type="column",
        background="#F2E9FD", foreground="#211748", muted="#564971", accent="#5335BD",
        divider="#CBBBE8", panel="#E0D0FC", cover_background="#F2E9FD", cover_foreground="#211748",
        cover_accent="#5335BD", emphasis_background="#4028A9", emphasis_foreground="#FFFFFF", emphasis_accent="#FFE36E",
    ),
    dict(
        slug="ink", name="国风", tagline="宣纸、水墨与朱砂点缀",
        description="国风、中式、水墨风。宣纸肌理、墨色山水与朱砂红、楷体标题、宋体文字、"
                    "中轴与装订线式排布。适用于传统文化、古典文学、诗词、地方历史、非遗、古建筑、人文课程与博物馆。"
                    "讲究留白和东方书卷气，适合用户要求水墨、山水、卷轴、古典中式等。",
        cover_layout="image", agenda_layout="centered", body_layout="sewn", chart_type="line",
        background="#F8F1E3", foreground="#2A2420", muted="#675A51", accent="#9B352C",
        divider="#D9C9B8", panel="#F0E4D2", cover_background="#F8F1E3", cover_foreground="#2A2420",
        cover_accent="#9B352C", emphasis_background="#772F28", emphasis_foreground="#FFF4E6", emphasis_accent="#F4D4BB",
        heading_font="KaiTi", body_font="SimSun",
    ),
]


def store_asset(path: Path, content: bytes) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"素材与其内容校验值不一致：{path.name}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        staged = Path(file.name)
        file.write(content)
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


async def seed(directory: Path) -> None:
    entries = []
    for item in TEMPLATES:
        filename = f"EduPloit-{item['name']}PPT模板.pptx"
        content = (directory / filename).read_bytes()
        slides = Presentation(BytesIO(content)).slides
        picture = next((shape.image for shape in slides[0].shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE), None)
        if picture is None or picture.ext not in {"png", "jpg"}:
            raise ValueError(f"找不到可复用的封面配图：{filename}")
        asset = f"{hashlib.sha256(picture.blob).hexdigest()}.{picture.ext}"
        spec = TemplateStyle.model_validate({
            **{key: value for key, value in item.items() if key != "description"},
            "version": 1, "cover_asset": asset,
        })
        entries.append((spec, item["description"], filename, content, picture.blob))

    vectors = await embed_styles([entry[1] for entry in entries], timeout=30)
    settings = get_settings()
    with database.get_engine().begin() as connection:
        for (spec, description, filename, content, picture), vector in zip(entries, vectors, strict=True):
            digest = hashlib.sha256(content).hexdigest()
            store_asset(settings.presentation_template_dir / "sources" / (digest + ".pptx"), content)
            store_asset(cover_path(spec.cover_asset), picture)
            saved = connection.execute(text("""
                INSERT INTO presentation_templates AS t
                    (slug, version, description, specification, source_sha256, source_filename, embedding_model, embedding)
                VALUES (:slug, :version, :description, CAST(:specification AS jsonb), :sha256, :filename,
                        :model, CAST(:embedding AS vector))
                ON CONFLICT (slug, version) DO UPDATE
                SET embedding_model = EXCLUDED.embedding_model, embedding = EXCLUDED.embedding
                WHERE t.source_sha256 = EXCLUDED.source_sha256 AND t.specification = EXCLUDED.specification
                      AND t.description = EXCLUDED.description
                RETURNING slug
            """), {
                "slug": spec.slug, "version": spec.version, "description": description,
                "specification": spec.model_dump_json(), "sha256": digest, "filename": filename,
                "model": settings.dashscope_embedding_model, "embedding": json.dumps(vector),
            }).scalar_one_or_none()
            if saved is None:
                raise ValueError(f"同版本模板的素材或规则已变更，请创建新版本：{spec.name}")
    print(f"已导入 {len(entries)} 套模板，向量维度 1024。素材目录 {settings.presentation_template_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="包含五份 EduPloit 原版 PPTX 的目录")
    asyncio.run(seed(parser.parse_args().directory))
