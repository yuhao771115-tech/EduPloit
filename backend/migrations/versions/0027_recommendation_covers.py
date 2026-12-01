"""Use official textbook covers for recommended chapters and exercises."""

from alembic import op
import sqlalchemy as sa


revision = "0027_recommendation_covers"
down_revision = "0026_resource_recommendations"
branch_labels = None
depends_on = None


catalog = sa.table(
    "recommended_learning_resources",
    sa.column("slug", sa.Text()),
    sa.column("cover_url", sa.Text()),
)

# Open Data Structures by Pat Morin, Athabasca University Press, CC BY-NC-ND 2.5 CA.
# https://www.aupress.ca/books/120226-open-data-structures/
COVER = "/assets/recommendation-covers/open-data-structures.jpg"
SLUGS = ("tree-traversal-reading", "tree-exercises")


def upgrade() -> None:
    op.execute(
        catalog.update()
        .where(catalog.c.slug.in_([op.inline_literal(slug) for slug in SLUGS]))
        .where(catalog.c.cover_url.is_(None))
        .values(cover_url=op.inline_literal(COVER))
    )


def downgrade() -> None:
    op.execute(
        catalog.update()
        .where(catalog.c.slug.in_([op.inline_literal(slug) for slug in SLUGS]))
        .where(catalog.c.cover_url == op.inline_literal(COVER))
        .values(cover_url=None)
    )
