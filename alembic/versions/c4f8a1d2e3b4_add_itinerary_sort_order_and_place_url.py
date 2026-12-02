"""add itinerary sort_order and place_url

Revision ID: c4f8a1d2e3b4
Revises: b31c9de0b9a2
Create Date: 2026-12-02 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c4f8a1d2e3b4"
down_revision: Union[str, None] = "b31c9de0b9a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("itinerary_items", sa.Column("place_url", sa.String(length=1000), nullable=True))
    op.add_column("itinerary_items", sa.Column("sort_order", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("itinerary_items", "sort_order")
    op.drop_column("itinerary_items", "place_url")
