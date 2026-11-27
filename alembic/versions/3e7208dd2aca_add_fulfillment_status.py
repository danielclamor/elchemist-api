"""add fulfillment status

Revision ID: 3e7208dd2aca
Revises: 87177b7625d0
Create Date: 2026-11-27 11:41:31.617048

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '3e7208dd2aca'
down_revision: Union[str, Sequence[str], None] = '87177b7625d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    fulfillment_status_enum = postgresql.ENUM(
        "NEEDS_MIXING",
        "MIXING",
        "READY_TO_PUMP",
        "PUMPING",
        "PUMPED",
        "FULFILLED",
        name="fulfillmentstatus",
        create_type=False,
    )
    fulfillment_status_enum.create(op.get_bind(), checkfirst=True)

    op.add_column(
        "order_batch_fulfillments",
        sa.Column(
            "status",
            fulfillment_status_enum,
            nullable=False,
            server_default=sa.text("'NEEDS_MIXING'"),
        ),
    )
    op.create_index(
        "ix_order_batch_fulfillments_status",
        "order_batch_fulfillments",
        ["status"],
    )

    # Backfill status based on existing batch state and pumped/labeled counts
    op.execute(
        """
        UPDATE order_batch_fulfillments obf
        SET status = (
            CASE
                WHEN obf.labeled_quantity >= obf.quantity THEN 'FULFILLED'
                WHEN obf.pumped_quantity >= obf.quantity THEN 'PUMPED'
                WHEN obf.batch_id IS NOT NULL AND EXISTS (
                    SELECT 1
                    FROM batches b
                    WHERE b.id = obf.batch_id
                      AND b.status = 'MIXED'
                ) THEN 'READY_TO_PUMP'
                WHEN obf.batch_id IS NOT NULL THEN 'MIXING'
                ELSE 'NEEDS_MIXING'
            END
        )::fulfillmentstatus;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_order_batch_fulfillments_status", table_name="order_batch_fulfillments")
    op.drop_column("order_batch_fulfillments", "status")
    op.execute("DROP TYPE IF EXISTS fulfillmentstatus;")
