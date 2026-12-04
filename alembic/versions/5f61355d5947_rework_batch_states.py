"""rework batch states

Revision ID: 5f61355d5947
Revises: 3f96a505ba55
Create Date: 2026-12-04 14:12:15.349100

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5f61355d5947'
down_revision: Union[str, Sequence[str], None] = '3f96a505ba55'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
  # 1. Allow physical_remaining_ml to be NULL when unmixed, and add depleted_at
  op.alter_column(
    "batches",
    "physical_remaining_ml",
    existing_type=sa.Numeric(10, 2),
    nullable=True,
  )
  op.add_column(
    "batches",
    sa.Column("depleted_at", sa.DateTime(timezone=True), nullable=True),
  )

  # 2. Ensure any MIXED row has mixed_at populated, and any IN_PROGRESS row has mixed_at = NULL & physical_remaining_ml = NULL
  op.execute(
    """
    UPDATE batches
    SET mixed_at = COALESCE(
      mixed_at,
      CASE
        WHEN batch_number ~ '^(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[0-9]{4}'
        THEN (
          TO_TIMESTAMP(SUBSTRING(batch_number FROM 1 FOR 8), 'MMDDYYYY')
          AT TIME ZONE 'America/Edmonton'
        )
        ELSE NULL
      END,
      created_at
    )
    WHERE status = 'MIXED';
    """
  )
  op.execute(
    """
    UPDATE batches
    SET
      mixed_at = NULL,
      physical_remaining_ml = NULL,
      depleted_at = NULL
    WHERE status = 'IN_PROGRESS';
    """
  )

  # 3. Backfill depleted_at for MIXED rows that were marked depleted/archived OR already have physical_remaining_ml <= 0
  op.execute(
    """
    UPDATE batches b
    SET 
      physical_remaining_ml = 0.00,
      depleted_at = COALESCE(
        (
          SELECT MAX(p.pumped_at)
          FROM pump_logs p
          WHERE p.batch_id = b.id
            AND p.pumped_at IS NOT NULL
        ),
        b.updated_at,
        b.mixed_at
      )
    WHERE b.mixed_at IS NOT NULL
      AND (
        b.is_depleted = true
        OR b.is_archived = true
        OR COALESCE(b.physical_remaining_ml, 0) <= 0
      );
    """
  )

  # 4. Drop old indexes, old check constraint, old columns, and batchstatus enum type
  op.drop_index("ix_batches_active", table_name="batches")
  op.drop_index("ix_batches_available_premix", table_name="batches")
  op.drop_constraint("ck_batch_mixed_requires_batch_number", "batches", type_="check")

  op.drop_column("batches", "status")
  op.drop_column("batches", "is_depleted")
  op.drop_column("batches", "is_archived")

  op.execute("DROP TYPE IF EXISTS batchstatus;")

  # 5. Create new partial indexes and timestamp-driven check constraints
  op.create_index(
    "ix_batches_active",
    "batches",
    ["mixed_at", "created_at"],
    unique=False,
    postgresql_where=sa.text("depleted_at IS NULL"),
  )
  op.create_index(
    "ix_batches_available_premix",
    "batches",
    ["formula_id", "mixed_at"],
    unique=False,
    postgresql_where=sa.text("mixed_at IS NOT NULL AND depleted_at IS NULL AND physical_remaining_ml > 0"),
  )

  op.create_check_constraint(
    "ck_batch_mixed_remaining_sync",
    "batches",
    "(mixed_at IS NULL AND physical_remaining_ml IS NULL) OR "
    "(mixed_at IS NOT NULL AND physical_remaining_ml >= 0)",
  )
  op.create_check_constraint(
    "ck_batch_mixed_requires_batch_number",
    "batches",
    "mixed_at IS NULL OR batch_number IS NOT NULL",
  )
  op.create_check_constraint(
    "ck_batch_depleted_consistency",
    "batches",
    "(depleted_at IS NULL AND (mixed_at IS NULL OR physical_remaining_ml > 0)) OR "
    "(depleted_at IS NOT NULL AND mixed_at IS NOT NULL AND physical_remaining_ml = 0)",
  )


def downgrade() -> None:
  op.drop_constraint("ck_batch_depleted_consistency", "batches", type_="check")
  op.drop_constraint("ck_batch_mixed_requires_batch_number", "batches", type_="check")
  op.drop_constraint("ck_batch_mixed_remaining_sync", "batches", type_="check")

  op.drop_index("ix_batches_available_premix", table_name="batches")
  op.drop_index("ix_batches_active", table_name="batches")

  batch_status_enum = sa.Enum("IN_PROGRESS", "MIXED", name="batchstatus")
  batch_status_enum.create(op.get_bind(), checkfirst=True)

  op.add_column(
    "batches",
    sa.Column("status", batch_status_enum, nullable=False, server_default="IN_PROGRESS"),
  )
  op.add_column(
    "batches",
    sa.Column("is_depleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
  )
  op.add_column(
    "batches",
    sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
  )

  op.execute(
    """
    UPDATE batches
    SET
      status = CASE WHEN mixed_at IS NOT NULL THEN 'MIXED'::batchstatus ELSE 'IN_PROGRESS'::batchstatus END,
      is_depleted = (depleted_at IS NOT NULL),
      is_archived = (depleted_at IS NOT NULL),
      physical_remaining_ml = COALESCE(physical_remaining_ml, 0.00);
    """
  )

  op.alter_column(
    "batches",
    "physical_remaining_ml",
    existing_type=sa.Numeric(10, 2),
    nullable=False,
  )
  op.alter_column("batches", "status", server_default=None)
  op.alter_column("batches", "is_depleted", server_default=None)
  op.alter_column("batches", "is_archived", server_default=None)

  op.create_check_constraint(
    "ck_batch_mixed_requires_batch_number",
    "batches",
    "(status = 'IN_PROGRESS') OR (status = 'MIXED' AND batch_number IS NOT NULL)",
  )
  op.create_index(
    "ix_batches_active",
    "batches",
    ["status", "created_at"],
    unique=False,
    postgresql_where=sa.text("is_archived = false"),
  )
  op.create_index(
    "ix_batches_available_premix",
    "batches",
    ["formula_id", "mixed_at"],
    unique=False,
    postgresql_where=sa.text("status = 'MIXED' AND is_depleted = false AND physical_remaining_ml > 0"),
  )

  op.drop_column("batches", "depleted_at")
