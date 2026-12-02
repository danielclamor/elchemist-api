"""rename CANCEL_ORDER to TOGGLE_CANCELED

Revision ID: 3e756478ba45
Revises: 1c306298ce60
Create Date: 2026-12-02 12:17:27.517889

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3e756478ba45'
down_revision: Union[str, Sequence[str], None] = '1c306298ce60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE orderactivitytype RENAME VALUE 'CANCEL_ORDER' TO 'TOGGLE_CANCELED';")


def downgrade() -> None:
    op.execute("ALTER TYPE orderactivitytype RENAME VALUE 'TOGGLE_CANCELED' TO 'CANCEL_ORDER';")

