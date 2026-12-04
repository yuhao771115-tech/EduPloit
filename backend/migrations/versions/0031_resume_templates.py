"""Seed the shared resume template library with local and RenderCV designs."""

from json import dumps
from pathlib import Path

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0031_resume_templates"
down_revision = "0030_lesson_video_dafeiyu"
branch_labels = None
depends_on = None

SOURCES = Path(__file__).resolve().parents[2] / "app" / "resume_templates"
RENDERCV_REVISION = "1d4b87bc427e4cf61c0ef49623c971b0e2224708"
RENDERCV_DESIGNS = (
    ("engineeringresumes", "工程简历", "黑白通栏标题线，适合突出技术经历。",
     {"color": "#20242a", "centered": True, "decoration": "section", "name_size": 25, "section_gap": 14}),
    ("moderncv", "现代标题", "左对齐页眉，蓝色短线标识每个版块。",
     {"color": "#245684", "centered": False, "decoration": "marker", "name_size": 25, "section_gap": 15}),
    ("sb2nov", "紧凑黑白", "紧凑的区段间距，保留清晰的黑白层级。",
     {"color": "#1f2125", "centered": True, "decoration": "section", "name_size": 22, "section_gap": 8}),
)


def upgrade() -> None:
    table = op.create_table(
        "resume_templates",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("design", JSONB(), nullable=False),
        sa.Column("source_url", sa.Text()),
        sa.Column("source_yaml", sa.Text()),
        sa.Column("source_license", sa.Text()),
    )
    seeds = [
        {"id": "classic", "name": "经典简约", "description": "居中页眉，深蓝标题与单条分隔线。",
         "design": {"color": "#263951", "centered": True, "decoration": "header"}},
        {"id": "accent", "name": "清新专业", "description": "左对齐页眉，顶部墨绿色强调线。",
         "design": {"color": "#0e6c63", "centered": False, "decoration": "band"}},
    ]
    license_text = (SOURCES / "LICENSE").read_text(encoding="utf-8")
    for theme, name, description, design in RENDERCV_DESIGNS:
        seeds.append({
            "id": theme, "name": name, "description": description, "design": design,
            "source_url": (f"https://github.com/rendercv/rendercv/blob/{RENDERCV_REVISION}/"
                           f"src/rendercv/schema/models/design/other_themes/{theme}.yaml"),
            "source_yaml": (SOURCES / f"{theme}.yaml").read_text(encoding="utf-8"),
            "source_license": license_text,
        })
    for index, seed in enumerate(seeds):
        # Bind the JSON text before casting so the migration also works in Alembic SQL mode.
        design = sa.cast(sa.literal(dumps(seed["design"])), JSONB())
        op.execute(table.insert().values(**{**seed, "sort_order": index, "design": design}))


def downgrade() -> None:
    op.drop_table("resume_templates")
