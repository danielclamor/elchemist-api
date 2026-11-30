"""refactor order status

Revision ID: fa0261c7ce2e
Revises: 1c1a6f0f673f
Create Date: 2026-11-27 17:56:46.530005

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fa0261c7ce2e'
down_revision: Union[str, Sequence[str], None] = '1c1a6f0f673f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

old_options = ("FULFILLED", "IN_PROGRESS", "PENDING", "MIXED", "PUMPED")
new_options = ("FULFILLED", "IN_PROGRESS", "PENDING")

old_enum = sa.Enum(*old_options, name="orderstatus")
new_enum = sa.Enum(*new_options, name="orderstatus")

def upgrade() -> None:
    # 1. Migrate existing rows before removing MIXED and PUMPED
    op.execute(
        """
        UPDATE orders
        SET status = 'IN_PROGRESS'
        WHERE status IN ('MIXED', 'PUMPED')
        """
    )
    op.alter_column("orders", "status", server_default=None)

    # 2. Swap the PostgreSQL enum type
    op.execute("ALTER TYPE orderstatus RENAME TO orderstatus_old")
    new_enum.create(op.get_bind())
    op.execute(
        """
        ALTER TABLE orders
        ALTER COLUMN status TYPE orderstatus
        USING status::text::orderstatus
        """
    )
    op.execute("DROP TYPE orderstatus_old")

    op.alter_column("orders", "status", server_default="PENDING")

def downgrade() -> None:
    # Note: MIXED and PUMPED rows converted to IN_PROGRESS cannot be restored automatically
    op.execute("ALTER TYPE orderstatus RENAME TO orderstatus_new")
    old_enum.create(op.get_bind())
    op.execute(
        """
        ALTER TABLE orders
        ALTER COLUMN status TYPE orderstatus
        USING status::text::orderstatus
        """
    )
    op.execute("DROP TYPE orderstatus_new")
