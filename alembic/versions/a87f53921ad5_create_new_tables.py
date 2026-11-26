"""create new tables

Revision ID: a87f53921ad5
Revises: b5c8e2d7f136
Create Date: 2026-11-26 12:00:07.613638

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'a87f53921ad5'
down_revision: Union[str, Sequence[str], None] = 'b5c8e2d7f136'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # =========================================================================
    # 1. CREATE NEW POSTGRESQL ENUMS
    # =========================================================================
    batch_status_enum = postgresql.ENUM("IN_PROGRESS", "MIXED", name="batchstatus", create_type=False)
    order_status_enum = postgresql.ENUM(
        "FULFILLED", "IN_PROGRESS", "PENDING", "MIXED", "PUMPED", name="orderstatus", create_type=False
    )
    order_activity_type_enum = postgresql.ENUM(
        "CREATED",
        "ADJUST_QUANTITY",
        "CHANGE_STATUS",
        "SWITCH_PRIORITY",
        "TOGGLE_ARCHIVED",
        "CANCEL_ORDER",
        name="orderactivitytype",
        create_type=False,
    )

    batch_status_enum.create(op.get_bind(), checkfirst=True)
    order_status_enum.create(op.get_bind(), checkfirst=True)
    order_activity_type_enum.create(op.get_bind(), checkfirst=True)

    # =========================================================================
    # 2. CREATE NEW TABLES (batches, batch_counters, orders, fulfillments, pump_logs)
    # =========================================================================
    op.create_table(
        "batch_counters",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )

    op.create_table(
        "batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("batch_number", sa.String(50), nullable=True),
        sa.Column(
            "formula_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("formulas.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("formula_name_snapshot", sa.String(255), nullable=True),
        sa.Column("target_nic_str", sa.Numeric(7, 6), nullable=True),
        sa.Column("status", batch_status_enum, nullable=False, server_default=sa.text("'IN_PROGRESS'")),
        sa.Column("recipe_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("batch_volume_ml", sa.Numeric(10, 2), nullable=True),
        sa.Column("batch_weight_g", sa.Numeric(10, 2), nullable=True),
        sa.Column("physical_remaining_ml", sa.Numeric(10, 2), nullable=True),
        sa.Column("is_depleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("mixed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "(status = 'IN_PROGRESS') OR (status = 'MIXED' AND batch_number IS NOT NULL)",
            name="ck_batch_mixed_requires_batch_number",
        ),
    )
    op.create_index("ix_batches_batch_number", "batches", ["batch_number"], unique=True)
    op.create_index("ix_batches_formula_id", "batches", ["formula_id"])
    op.create_index("ix_batches_status", "batches", ["status"])
    op.create_index(
        "ix_batches_active",
        "batches",
        ["created_at"],
        postgresql_where=sa.text("is_archived = false"),
    )
    op.create_index(
        "ix_batches_available_premix",
        "batches",
        ["formula_id", "mixed_at"],
        postgresql_where=sa.text("status = 'MIXED' AND is_depleted = false AND physical_remaining_ml > 0"),
    )

    op.create_table(
        "order_counters",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False, server_default=sa.text("1")),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default=sa.text("999")),
        sa.CheckConstraint("id = 1", name="ck_order_counter_single_row"),
    )

    op.create_table(
        "orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("order_number", sa.String(20), nullable=False),
        sa.Column("eliquid_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("eliquids.id"), nullable=False),
        sa.Column("custom_nic_level", sa.Numeric(4, 1), nullable=True),
        sa.Column("ordered_quantity", sa.Integer(), nullable=True),
        sa.Column("fulfilled_quantity", sa.Integer(), nullable=True),
        sa.Column("status", order_status_enum, nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("is_priority", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_overrun", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_canceled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("hq_location_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("locations.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "custom_nic_level IS NULL OR custom_nic_level >= 0",
            name="ck_order_custom_nic_range",
        ),
    )
    op.create_index("ix_orders_order_number", "orders", ["order_number"], unique=True)
    op.create_index("ix_orders_eliquid_id", "orders", ["eliquid_id"])
    op.create_index("ix_orders_hq_location_id", "orders", ["hq_location_id"])
    op.create_index(
        "ix_orders_active",
        "orders",
        ["created_at"],
        postgresql_where=sa.text("is_archived = false"),
    )

    op.create_table(
        "order_allocations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("location_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("locations.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.UniqueConstraint("order_id", "location_id", name="uq_order_allocations_order_location"),
        sa.CheckConstraint("quantity > 0", name="ck_order_allocations_quantity_positive"),
    )
    op.create_index("ix_order_allocations_order_id", "order_allocations", ["order_id"])
    op.create_index("ix_order_allocations_location_id", "order_allocations", ["location_id"])

    op.create_table(
        "order_activity_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("type", order_activity_type_enum, nullable=False),
        sa.Column("old_value", sa.String(255), nullable=True),
        sa.Column("new_value", sa.String(255), nullable=True),
        sa.Column("triggered_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_order_activity_logs_order_id", "order_activity_logs", ["order_id"])

    op.create_table(
        "order_batch_fulfillments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "batch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("batches.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("pumped_quantity", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("labeled_quantity", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_fulfillment_quantity_positive"),
        sa.CheckConstraint("pumped_quantity >= 0 AND pumped_quantity <= quantity", name="ck_fulfillment_pumped_range"),
        sa.CheckConstraint(
            "labeled_quantity >= 0 AND labeled_quantity <= pumped_quantity", name="ck_fulfillment_labeled_range"
        ),
    )
    op.create_index("ix_order_batch_fulfillments_order_id", "order_batch_fulfillments", ["order_id"])
    op.create_index("ix_order_batch_fulfillments_batch_id", "order_batch_fulfillments", ["batch_id"])
    op.create_index(
        "ix_fulfillments_needs_mixing",
        "order_batch_fulfillments",
        ["created_at"],
        postgresql_where=sa.text("batch_id IS NULL"),
    )
    op.create_index(
        "ix_fulfillments_active_work",
        "order_batch_fulfillments",
        ["batch_id"],
        postgresql_where=sa.text("labeled_quantity < quantity"),
    )

    op.create_table(
        "pump_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "fulfillment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("order_batch_fulfillments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("batches.id"), nullable=False),
        sa.Column("bottles_pumped", sa.Integer(), nullable=False),
        sa.Column("starting_ml", sa.Numeric(10, 2), nullable=False),
        sa.Column("ending_ml", sa.Numeric(10, 2), nullable=False),
        sa.Column("expected_used_ml", sa.Numeric(10, 2), nullable=False),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("pumped_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("ending_ml <= starting_ml AND ending_ml >= 0", name="ck_pump_log_valid_readings"),
        sa.CheckConstraint("bottles_pumped > 0", name="ck_pump_log_positive_bottles"),
    )
    op.create_index("ix_pump_logs_fulfillment_id", "pump_logs", ["fulfillment_id"])
    op.create_index("ix_pump_logs_batch_id", "pump_logs", ["batch_id"])

    # =========================================================================
    # 3. BACKFILL DATA FROM LEGACY TABLES (LEGACY TABLES REMAIN INTACT)
    # =========================================================================
    op.execute(
        """
        INSERT INTO batch_counters (date, last_number)
        SELECT date, last_number FROM mix_session_counters;
        """
    )

    op.execute(
        """
        INSERT INTO batches (
            id, batch_number, formula_id, formula_name_snapshot, target_nic_str,
            status, recipe_snapshot, batch_volume_ml, batch_weight_g,
            physical_remaining_ml, is_depleted, mixed_at, is_archived, created_at, updated_at
        )
        SELECT
            ms.id,
            CASE
                WHEN ms.status::text = 'MIXED' THEN COALESCE(NULLIF(ms.batch_code, ''), ms.session_number)
                ELSE NULL
            END AS batch_number,
            ms.formula_id,
            ms.formula_name_snapshot,
            f.target_nic_str,
            ms.status::text::batchstatus,
            ms.recipe_snapshot,
            ms.batch_volume_ml,
            ms.batch_weight_g,
            CASE
                WHEN ms.status::text = 'MIXED' AND EXISTS (
                    SELECT 1 FROM production_orders po
                    WHERE po.mix_session_id = ms.id
                      AND po.status::text = 'MIXED'
                      AND po.is_canceled = false
                ) THEN COALESCE(ms.batch_volume_ml, 0.00)
                WHEN ms.status::text = 'MIXED' THEN 0.00
                ELSE NULL
            END AS physical_remaining_ml,
            CASE
                WHEN ms.status::text = 'MIXED' AND EXISTS (
                    SELECT 1 FROM production_orders po
                    WHERE po.mix_session_id = ms.id
                      AND po.status::text = 'MIXED'
                      AND po.is_canceled = false
                ) THEN false
                WHEN ms.status::text = 'MIXED' THEN true
                ELSE false
            END AS is_depleted,
            ms.mixed_at,
            CASE
                WHEN ms.status::text = 'MIXED' AND EXISTS (
                    SELECT 1 FROM production_orders po
                    WHERE po.mix_session_id = ms.id
                      AND po.status::text = 'MIXED'
                      AND po.is_canceled = false
                ) THEN false
                ELSE ms.is_archived
            END AS is_archived,
            ms.created_at,
            ms.updated_at
        FROM mix_sessions ms
        LEFT JOIN formulas f ON f.id = ms.formula_id;
        """
    )

    op.execute(
        """
        INSERT INTO order_counters (id, last_number)
        SELECT id, last_number FROM production_order_counter;
        """
    )

    op.execute(
        """
        INSERT INTO orders (
            id, order_number, eliquid_id, custom_nic_level,
            ordered_quantity, fulfilled_quantity, status,
            is_priority, is_overrun, is_archived, is_canceled, hq_location_id,
            created_at, updated_at
        )
        SELECT
            po.id,
            po.order_number,
            po.eliquid_id,
            NULL AS custom_nic_level,
            po.ordered_quantity,
            po.fulfilled_quantity,
            po.status::text::orderstatus,
            po.is_priority,
            false AS is_overrun,
            po.is_archived,
            po.is_canceled,
            po.hq_location_id,
            po.created_at,
            po.updated_at
        FROM production_orders po;
        """
    )

    op.execute(
        """
        INSERT INTO order_allocations (id, order_id, location_id, quantity)
        SELECT id, production_order_id, location_id, quantity
        FROM production_order_allocations;
        """
    )

    op.execute(
        """
        INSERT INTO order_activity_logs (id, order_id, type, old_value, new_value, triggered_at)
        SELECT
            id,
            production_order_id,
            type::text::orderactivitytype,
            old_value,
            new_value,
            triggered_at
        FROM production_order_activity_logs
        WHERE type::text != 'ASSIGN_MIX_SESSION';
        """
    )

    op.execute(
        """
        INSERT INTO order_batch_fulfillments (
            id, order_id, batch_id, quantity, pumped_quantity, labeled_quantity, created_at, updated_at
        )
        SELECT
            gen_random_uuid(),
            po.id,
            po.mix_session_id,
            po.ordered_quantity,
            CASE
                WHEN po.status::text IN ('PUMPED', 'FULFILLED') THEN COALESCE(po.fulfilled_quantity, po.ordered_quantity)
                ELSE 0
            END AS pumped_quantity,
            CASE
                WHEN po.status::text = 'FULFILLED' THEN COALESCE(po.fulfilled_quantity, po.ordered_quantity)
                ELSE 0
            END AS labeled_quantity,
            po.created_at,
            po.updated_at
        FROM production_orders po
        WHERE po.ordered_quantity IS NOT NULL AND po.ordered_quantity > 0;
        """
    )

    # =========================================================================
    # 4. DROP REMOVED COLUMN ON FORMULAS
    # =========================================================================
    op.drop_column("formulas", "is_pre_mix")


def downgrade() -> None:
    op.add_column(
        "formulas",
        sa.Column("is_pre_mix", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    op.drop_table("pump_logs")
    op.drop_table("order_batch_fulfillments")
    op.drop_table("order_activity_logs")
    op.drop_table("order_allocations")
    op.drop_table("orders")
    op.drop_table("order_counters")
    op.drop_table("batches")
    op.drop_table("batch_counters")

    op.execute("DROP TYPE IF EXISTS orderactivitytype;")
    op.execute("DROP TYPE IF EXISTS orderstatus;")
    op.execute("DROP TYPE IF EXISTS batchstatus;")