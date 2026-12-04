"""Add structured resume designs for campus recruiting and project portfolios."""

from json import dumps

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0032_designed_resumes"
down_revision = "0031_resume_templates"
branch_labels = None
depends_on = None

DESIGNS = (
    ("scholar-blue", "校招蓝线", "居中姓名、蓝色栏目线，突出教育、项目和科研。",
     {"color": "#205994", "centered": True, "decoration": "scholar", "name_size": 25, "section_gap": 9}),
    ("navy-banner", "深蓝职场", "通栏深蓝页眉和栏目带，突出岗位与实习经历。",
     {"color": "#213959", "centered": False, "decoration": "banner", "name_size": 25, "section_gap": 10}),
    ("jade-portfolio", "青绿项目集", "浅青栏目底色，项目标题与角色分列。",
     {"color": "#176255", "centered": False, "decoration": "portfolio", "name_size": 27, "section_gap": 10}),
)


def upgrade() -> None:
    table = sa.table("resume_templates", sa.column("id"), sa.column("name"), sa.column("description"),
                     sa.column("sort_order"), sa.column("design"))
    for index, (key, name, description, design) in enumerate(DESIGNS, start=-3):
        op.execute(table.insert().values(id=key, name=name, description=description, sort_order=index,
                                         design=sa.cast(sa.literal(dumps(design)), JSONB())))


def downgrade() -> None:
    table = sa.table("resume_templates", sa.column("id", sa.String()))
    op.execute(table.delete().where(table.c.id.in_([key for key, *_ in DESIGNS])))
