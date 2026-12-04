"""Add Dafeiyu to the selectable lesson video presenters."""

from alembic import op


revision = "0030_lesson_video_dafeiyu"
down_revision = "0029_course_reading"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("lesson_video_jobs_presenter_check", "lesson_video_jobs", type_="check")
    op.create_check_constraint(
        "lesson_video_jobs_presenter_check", "lesson_video_jobs", "presenter IN ('male', 'female', 'dafeiyu')"
    )


def downgrade() -> None:
    op.drop_constraint("lesson_video_jobs_presenter_check", "lesson_video_jobs", type_="check")
    op.create_check_constraint(
        "lesson_video_jobs_presenter_check", "lesson_video_jobs", "presenter IN ('male', 'female')"
    )
