"""merge migration heads

Revision ID: e125356488b6
Revises: 8fe4de76af48, c4f8a1d2e3b4
Create Date: 2026-12-02 15:41:19.313740

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e125356488b6'
down_revision: Union[str, None] = ('8fe4de76af48', 'c4f8a1d2e3b4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
