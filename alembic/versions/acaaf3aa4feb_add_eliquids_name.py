"""add eliquids.name

Revision ID: acaaf3aa4feb
Revises: ff397791c117
Create Date: 2026-12-14 12:01:17.556217

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'acaaf3aa4feb'
down_revision: Union[str, Sequence[str], None] = 'ff397791c117'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
  op.add_column("eliquids", sa.Column("name", sa.String(length=100), nullable=True))
  
  op.execute(
    """
    UPDATE eliquids
    SET name = (CASE
      WHEN nic_level = 'CUSTOM' THEN 'Custom '
      ELSE '' END) || f.name
    FROM flavors f
    WHERE f.id = eliquids.flavor_id
    """
  )
  
  op.alter_column("eliquids", "name", nullable=False)
  
  op.alter_column("eliquids", "description", new_column_name="full_description")


def downgrade() -> None:
  op.alter_column("eliquids", "full_description", new_column_name="description")
  op.drop_column("eliquids", "name")
