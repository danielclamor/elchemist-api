"""alter eliquids.nic_level to nullable for custom

Revision ID: bb93096fb404
Revises: 238382041585
Create Date: 2026-12-24 15:21:41.612205

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bb93096fb404'
down_revision: Union[str, Sequence[str], None] = '238382041585'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
      "eliquids",
      "nic_level",
      existing_type=sa.String(20),
      nullable=True,
    )
    
    op.execute(
      """
      UPDATE eliquids
      SET nic_level = NULL
      WHERE nic_level = 'CUSTOM';
      """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE eliquids
        SET nic_level = 'CUSTOM'
        WHERE nic_level IS NULL;
        """
    )

    op.alter_column(
        "eliquids",
        "nic_level",
        existing_type=sa.String(),
        nullable=False,
    )