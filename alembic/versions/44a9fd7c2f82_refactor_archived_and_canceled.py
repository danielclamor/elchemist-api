"""refactor archived and canceled

Revision ID: 44a9fd7c2f82
Revises: 3e756478ba45
Create Date: 2026-12-04 12:14:23.970789

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '44a9fd7c2f82'
down_revision: Union[str, Sequence[str], None] = '3e756478ba45'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
  # 1. Add nullable timestamp columns
  op.add_column("orders", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
  op.add_column("orders", sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True))

  # 2. Backfill canceled_at from order_activity_logs (latest TOGGLE_CANCELED -> true), fallback to updated_at
  op.execute(
    """
    UPDATE orders o
    SET canceled_at = COALESCE(
      (
        SELECT MAX(l.triggered_at)
        FROM order_activity_logs l
        WHERE l.order_id = o.id
          AND l.type = 'TOGGLE_CANCELED'
          AND LOWER(COALESCE(l.new_value, '')) = 'true'
      ),
      o.updated_at
    )
    WHERE o.is_canceled = true;
    """
  )

  # 3. Backfill closed_at:
  #    - Remains NULL if any fulfillment on the order is still open (status != 'FULFILLED' or labeled_quantity < quantity).
  #    - Otherwise, if the order was canceled, archived, or FULFILLED, populate from:
  #        1) latest CHANGE_STATUS -> FULFILLED timestamp in order_activity_logs
  #        2) canceled_at (if canceled)
  #        3) latest TOGGLE_ARCHIVED -> true timestamp in order_activity_logs
  #        4) o.updated_at fallback
  op.execute(
    """
    UPDATE orders o
    SET closed_at = COALESCE(
      (
        SELECT MAX(l.triggered_at)
        FROM order_activity_logs l
        WHERE l.order_id = o.id
          AND l.type = 'CHANGE_STATUS'
          AND UPPER(COALESCE(l.new_value, '')) = 'FULFILLED'
      ),
      o.canceled_at,
      (
        SELECT MAX(l.triggered_at)
        FROM order_activity_logs l
        WHERE l.order_id = o.id
          AND l.type = 'TOGGLE_ARCHIVED'
          AND LOWER(COALESCE(l.new_value, '')) = 'true'
      ),
      o.updated_at
    )
    WHERE NOT EXISTS (
      SELECT 1
      FROM fulfillments f
      WHERE f.order_id = o.id
        AND (f.status != 'FULFILLED' OR f.labeled_quantity < f.quantity)
    )
    AND (
      o.is_canceled = true
      OR o.is_archived = true
      OR o.status = 'FULFILLED'
    );
    """
  )

  # 4. Replace partial index and drop old boolean columns
  op.drop_index("ix_orders_active", table_name="orders")
  op.drop_column("orders", "is_archived")
  op.drop_column("orders", "is_canceled")
  # Uncomment the next line ONLY if you are also dropping Order.status:
  # op.drop_column("orders", "status")

  op.create_index(
    "ix_orders_active",
    "orders",
    ["created_at"],
    unique=False,
    postgresql_where=sa.text("closed_at IS NULL"),
  )


def downgrade() -> None:
  op.drop_index("ix_orders_active", table_name="orders")

  op.add_column(
    "orders",
    sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
  )
  op.add_column(
    "orders",
    sa.Column("is_canceled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
  )

  op.execute(
    """
    UPDATE orders
    SET
      is_archived = (closed_at IS NOT NULL),
      is_canceled = (canceled_at IS NOT NULL);
    """
  )

  op.alter_column("orders", "is_archived", server_default=None)
  op.alter_column("orders", "is_canceled", server_default=None)

  op.create_index(
    "ix_orders_active",
    "orders",
    ["created_at"],
    unique=False,
    postgresql_where=sa.text("is_archived = false"),
  )

  op.drop_column("orders", "canceled_at")
  op.drop_column("orders", "closed_at")
