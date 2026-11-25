"""Install versioned algorithm assessment and training questions."""

import json
from pathlib import Path
import runpy

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0008_algorithm_bank"
down_revision = "0007_media_generation"
branch_labels = None
depends_on = None
DATA = Path(__file__).resolve().parents[1]


def source_url(reference: str) -> str:
    family, key = reference.split("/", 1)
    return {
        "L": f"https://leetcode.com/problems/{key}/",
        "C": f"https://cses.fi/problemset/task/{key}/",
        "H": f"https://cses.fi/book/book.pdf#page={key}",
    }[family]


def rows():
    seed = runpy.run_path(str(DATA / "algorithm_diagnostic_v1.py"))
    for bank, choices in seed["CHOICES"].items():
        for index, (key, topic, source, prompt, options, correct, explanation) in enumerate(choices):
            yield dict(bank=bank, id=key, position=index, title=topic, topic=topic, difficulty=1, source_url=source,
                       kind="choice", content=dict(prompt=prompt, options=options, correct=correct, explanation=explanation))
    for bank, problems in seed["CODING"].items():
        for index, (key, title, topic, level, source, params, prompt, starter, cases) in enumerate(problems, start=7):
            yield dict(bank=bank, id=key, position=index, title=title, topic=topic, difficulty=level, source_url=source,
                       kind="code", content=dict(prompt=prompt, parameters=params.split(","), starter=starter, cases=cases))
    for index, line in enumerate((DATA / "algorithm_training_v1.txt").read_text(encoding="utf-8").splitlines()[1:]):
        key, title, topic, level, source, params, prompt, cases = line.split("|")
        yield dict(bank="training", id=key, position=index, title=title, topic=topic, difficulty=int(level),
                   source_url=source_url(source), kind="code",
                   content=dict(prompt=prompt, parameters=params.split(","), cases=json.loads(cases)))


def upgrade() -> None:
    table = op.create_table(
        "algorithm_questions",
        sa.Column("bank", sa.Text(), primary_key=True),
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.Integer(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("content", JSONB(), nullable=False),
        sa.UniqueConstraint("bank", "position"),
        sa.CheckConstraint("bank IN ('python', 'cpp', 'training')"),
        sa.CheckConstraint("kind IN ('choice', 'code') AND (bank <> 'training' OR kind = 'code')"),
        sa.CheckConstraint("difficulty BETWEEN 1 AND 3"),
        sa.CheckConstraint("jsonb_typeof(content) = 'object'"),
    )
    question_rows = list(rows())
    assert len(question_rows) == 120
    if op.get_context().as_sql:
        # Alembic cannot render JSONB literals with its generic bulk insertion.
        for row in question_rows:
            values = ["'" + str(value).replace("'", "''") + "'" for value in (
                row["bank"], row["id"], row["position"], row["kind"], row["title"], row["topic"],
                row["difficulty"], row["source_url"], json.dumps(row["content"], ensure_ascii=False),
            )]
            op.get_context().impl.static_output(
                "INSERT INTO algorithm_questions (bank, id, position, kind, title, topic, difficulty, source_url, content) "
                f"VALUES ({', '.join(values)});"
            )
    else:
        op.bulk_insert(table, question_rows)


def downgrade() -> None:
    op.drop_table("algorithm_questions")
