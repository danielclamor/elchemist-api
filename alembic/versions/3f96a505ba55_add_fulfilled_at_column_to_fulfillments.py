"""add fulfilled_at column to fulfillments

Revision ID: 3f96a505ba55
Revises: 44a9fd7c2f82
Create Date: 2026-12-04 13:43:42.389554

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3f96a505ba55'
down_revision: Union[str, Sequence[str], None] = '44a9fd7c2f82'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
  op.add_column(
    "fulfillments",
    sa.Column("fulfilled_at", sa.DateTime(timezone=True), nullable=True),
  )

  op.execute(
    """
    UPDATE fulfillments
    SET fulfilled_at = updated_at
    WHERE status = 'FULFILLED'
       OR labeled_quantity >= quantity;
    """
  )


def downgrade() -> None:
  op.drop_column("fulfillments", "fulfilled_at")
