"""rename order_batch_fulfillments to fulfillments

Revision ID: 7bb838a8dbb5
Revises: 1dcb28ef4451
Create Date: 2026-12-01 10:42:50.181244

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7bb838a8dbb5'
down_revision: Union[str, Sequence[str], None] = '1dcb28ef4451'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Rename table
    op.rename_table("order_batch_fulfillments", "fulfillments")

    # 2. Rename standard indexes so Alembic autogenerate stays 100% happy
    op.execute("ALTER INDEX ix_order_batch_fulfillments_order_id RENAME TO ix_fulfillments_order_id;")
    op.execute("ALTER INDEX ix_order_batch_fulfillments_batch_id RENAME TO ix_fulfillments_batch_id;")
    op.execute("ALTER INDEX ix_order_batch_fulfillments_status RENAME TO ix_fulfillments_status;")
    op.execute(
        "ALTER INDEX IF EXISTS ix_order_batch_fulfillments_fulfillment_number RENAME TO ix_fulfillments_fulfillment_number;"
    )

    # 3. Update ForeignKey on pump_logs to point to fulfillments.id
    op.drop_constraint("pump_logs_fulfillment_id_fkey", "pump_logs", type_="foreignkey")
    op.create_foreign_key(
        "pump_logs_fulfillment_id_fkey",
        "pump_logs",
        "fulfillments",
        ["fulfillment_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("pump_logs_fulfillment_id_fkey", "pump_logs", type_="foreignkey")
    op.create_foreign_key(
        "pump_logs_fulfillment_id_fkey",
        "pump_logs",
        "order_batch_fulfillments",
        ["fulfillment_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.execute(
        "ALTER INDEX IF EXISTS ix_fulfillments_fulfillment_number RENAME TO ix_order_batch_fulfillments_fulfillment_number;"
    )
    op.execute("ALTER INDEX ix_fulfillments_status RENAME TO ix_order_batch_fulfillments_status;")
    op.execute("ALTER INDEX ix_fulfillments_batch_id RENAME TO ix_order_batch_fulfillments_batch_id;")
    op.execute("ALTER INDEX ix_fulfillments_order_id RENAME TO ix_order_batch_fulfillments_order_id;")

    op.rename_table("fulfillments", "order_batch_fulfillments")