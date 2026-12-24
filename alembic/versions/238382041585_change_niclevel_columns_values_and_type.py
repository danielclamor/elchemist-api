"""change niclevel columns values and type

Revision ID: 238382041585
Revises: 66130374e81d
Create Date: 2026-12-24 15:04:32.212817

"""
from decimal import Decimal
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '238382041585'
down_revision: Union[str, Sequence[str], None] = '66130374e81d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NIC_LEVEL_MAPPER: dict[str, (Decimal, str)] = {
  **{f"MG_{i / 2:g}".replace(".", "_"): ((Decimal(i) / Decimal(2)).quantize(Decimal("0.1")), f"{i / 2:g}mg") for i in range(0, 41)},
  "HIT_35": (Decimal("20.0"), "Hit35"),
  "HIT_50": (Decimal("20.0"), "Hit50"),
}

NIC_LEVELS: dict[str, Decimal] = {
  **{f"{i/2:g}mg": (Decimal(i)/Decimal(2)).quantize(Decimal("0.1")) for i in range(0, 41)},
  "Hit35" : Decimal("20.0"),
  "Hit50" : Decimal("20.0"),
}

def parse_custom_nic_to_label(nic_level: str) -> str:
  normalized = nic_level.strip()
  if normalized not in NIC_LEVEL_MAPPER:
    if normalized in NIC_LEVELS:
      return normalized
    raise ValueError(
      f"Invalid custom nicotine level '{nic_level}'. "
      "Must be MG_0-MG_20 (in 0.5mg increments as 0_5), 'HIT_35', or 'HIT_50'."
    )
  return NIC_LEVEL_MAPPER[normalized][1]


def _build_case_expr(column_name: str, when_clauses: str) -> str:
    return f"""
        CASE TRIM({column_name}::text)
        {when_clauses}
            ELSE TRIM({column_name}::text)
        END
    """


def upgrade() -> None:
    when_clauses = "\n".join(
        f"            WHEN '{k}' THEN '{v[1]}'"
        for k, v in NIC_LEVEL_MAPPER.items()
    )
    valid_labels = ", ".join(f"'{k}'" for k in NIC_LEVELS.keys())

    # 1. Update batches.nic_level (assuming it is already a String/VARCHAR)
    batches_case = _build_case_expr("nic_level", when_clauses)
    op.execute(f"""
        UPDATE batches
        SET nic_level = {batches_case}
        WHERE nic_level IS NOT NULL
          AND TRIM(nic_level::text) NOT IN ({valid_labels});
    """)

    # 2. Update orders.custom_nic_level (assuming it is already a String/VARCHAR)
    orders_case = _build_case_expr("custom_nic_level", when_clauses)
    op.execute(f"""
        UPDATE orders
        SET custom_nic_level = {orders_case}
        WHERE custom_nic_level IS NOT NULL
          AND TRIM(custom_nic_level::text) NOT IN ({valid_labels});
    """)

    # 3. Alter eliquids.nic_level from ENUM to String and map values
    eliquids_case = _build_case_expr("nic_level", when_clauses)
    op.alter_column(
        "eliquids",
        "nic_level",
        existing_type=sa.Enum(name="niclevel"),
        type_=sa.String(),
        postgresql_using=eliquids_case,
    )

def _build_reverse_case_expr(column_name: str, when_clauses: str) -> str:
    return f"""
        CASE TRIM({column_name}::text)
        {when_clauses}
            ELSE TRIM({column_name}::text)
        END
    """

def downgrade() -> None:
    # Build reverse mapping: "WHEN '0mg' THEN 'MG_0' WHEN '0.5mg' THEN 'MG_0_5' ..."
    reverse_when_clauses = "\n".join(
        f"            WHEN '{v[1]}' THEN '{k}'"
        for k, v in NIC_LEVEL_MAPPER.items()
    )
    enum_keys = ", ".join(f"'{k}'" for k in NIC_LEVEL_MAPPER.keys())

    # 1. Ensure the PostgreSQL ENUM type exists before casting back to it
    niclevel_enum = postgresql.ENUM(
        *NIC_LEVEL_MAPPER.keys(),
        name="niclevel",
        create_type=False,
    )
    niclevel_enum.create(op.get_bind(), checkfirst=True)

    # 2. Alter eliquids.nic_level from String back to ENUM and map values back
    eliquids_reverse_case = _build_reverse_case_expr("nic_level", reverse_when_clauses)
    op.alter_column(
        "eliquids",
        "nic_level",
        existing_type=sa.String(),
        type_=niclevel_enum,
        postgresql_using=f"({eliquids_reverse_case})::niclevel",
    )

    # 3. Revert orders.custom_nic_level values back to enum-style keys
    orders_reverse_case = _build_reverse_case_expr("custom_nic_level", reverse_when_clauses)
    op.execute(f"""
        UPDATE orders
        SET custom_nic_level = {orders_reverse_case}
        WHERE custom_nic_level IS NOT NULL
          AND TRIM(custom_nic_level::text) NOT IN ({enum_keys});
    """)

    # 4. Revert batches.nic_level values back to enum-style keys
    batches_reverse_case = _build_reverse_case_expr("nic_level", reverse_when_clauses)
    op.execute(f"""
        UPDATE batches
        SET nic_level = {batches_reverse_case}
        WHERE nic_level IS NOT NULL
          AND TRIM(nic_level::text) NOT IN ({enum_keys});
    """)