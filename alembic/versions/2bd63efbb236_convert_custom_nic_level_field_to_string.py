"""convert custom nic level field to string

Revision ID: 2bd63efbb236
Revises: 5f61355d5947
Create Date: 2026-12-07 16:02:59.939520

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2bd63efbb236'
down_revision: Union[str, Sequence[str], None] = '5f61355d5947'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
  # 1. Add the new String(20) column
  op.add_column(
    "orders",
    sa.Column("custom_nic_level", sa.String(length=20), nullable=True),
  )

  # 2. Backfill existing numeric values:
  #    35 -> 'hit35', 50 -> 'hit50', 6.0 -> '6mg', 6.5 -> '6.5mg'
  op.execute(
    """
    UPDATE orders
    SET custom_nic_level = CASE
      WHEN custom_nic_level_mg = 35 THEN 'hit35'
      WHEN custom_nic_level_mg = 50 THEN 'hit50'
      ELSE TRIM(TRAILING '.' FROM TRIM(TRAILING '0' FROM custom_nic_level_mg::text)) || 'mg'
    END
    WHERE custom_nic_level_mg IS NOT NULL;
    """
  )

  # 3. Drop the old numeric check constraint (if present) and old column
  op.execute("ALTER TABLE orders DROP CONSTRAINT IF EXISTS ck_order_custom_nic_range;")
  op.drop_column("orders", "custom_nic_level_mg")


def downgrade() -> None:
  # 1. Re-add numeric column
  op.add_column(
    "orders",
    sa.Column("custom_nic_level_mg", sa.Numeric(precision=5, scale=2), nullable=True),
  )

  # 2. Convert strings back to numeric values
  op.execute(
    """
    UPDATE orders
    SET custom_nic_level_mg = CASE
      WHEN LOWER(custom_nic_level) = 'hit35' THEN 35.00
      WHEN LOWER(custom_nic_level) = 'hit50' THEN 50.00
      ELSE REPLACE(LOWER(custom_nic_level), 'mg', '')::numeric(5, 2)
    END
    WHERE custom_nic_level IS NOT NULL;
    """
  )

  # 3. Restore check constraint and drop string column
  op.create_check_constraint(
    "ck_order_custom_nic_range",
    "orders",
    "custom_nic_level_mg IS NULL OR custom_nic_level_mg >= 0",
  )
  op.drop_column("orders", "custom_nic_level")