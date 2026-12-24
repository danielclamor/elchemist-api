"""add batches.nic_level

Revision ID: 66130374e81d
Revises: 7419904f031b
Create Date: 2026-12-24 11:01:53.786949

"""
from decimal import Decimal
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '66130374e81d'
down_revision: Union[str, Sequence[str], None] = '7419904f031b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.add_column('batches', sa.Column('nic_level', sa.String(20), nullable=True))
    
    op.execute(
      """
      UPDATE batches b
      SET nic_level = first_match.resolved_nic_level
      FROM (
        SELECT DISTINCT ON (f.batch_id)
          f.batch_id,
          COALESCE(o.custom_nic_level::text, e.nic_level::text) AS resolved_nic_level
        FROM fulfillments f
        JOIN orders o ON o.id = f.order_id
        LEFT JOIN eliquids e ON e.id = o.eliquid_id
        WHERE f.batch_id IS NOT NULL
        ORDER BY f.batch_id, f.id ASC
      ) first_match
      WHERE b.id = first_match.batch_id
        AND first_match.resolved_nic_level IS NOT NULL;
      """
    )

    op.alter_column('batches', 'nic_level', nullable=False)
    op.alter_column('batches', 'target_nic_str', nullable=False)

def downgrade() -> None:
    op.alter_column('batches', 'target_nic_str', nullable=True)
    op.drop_column('batches', 'nic_level')
