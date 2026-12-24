"""alter formulas.nic_level to nullable for custom

Revision ID: b513e70da30a
Revises: bb93096fb404
Create Date: 2026-12-24 15:34:40.209567

"""
from decimal import Decimal
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b513e70da30a'
down_revision: Union[str, Sequence[str], None] = 'bb93096fb404'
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

    # 1. Drop the check constraint bound to the old niclevel enum
    op.drop_constraint("ck_formula_not_custom_nic", "formulas", type_="check")

    # 2. Alter column from ENUM to String and make nullable (per your migration docstring)
    formulas_case = _build_case_expr("nic_level", when_clauses)
    op.alter_column(
        "formulas",
        "nic_level",
        existing_type=sa.Enum(name="niclevel"),
        type_=sa.String(),
        nullable=True,
        postgresql_using=formulas_case,
    )

    # 3. Recreate the check constraint against VARCHAR
    # (Note: In SQL, NULL != 'CUSTOM' evaluates to UNKNOWN, which passes CHECK constraints)
    op.create_check_constraint(
        "ck_formula_not_custom_nic",
        "formulas",
        "nic_level != 'CUSTOM'",
    )


def downgrade() -> None:
    reverse_when_clauses = "\n".join(
        f"            WHEN '{v[1]}' THEN '{k}'"
        for k, v in NIC_LEVEL_MAPPER.items()
    )

    # 1. Drop the VARCHAR check constraint first
    op.drop_constraint("ck_formula_not_custom_nic", "formulas", type_="check")

    # 2. Ensure the PostgreSQL ENUM type exists (include 'CUSTOM' if the constraint references it)
    niclevel_enum = postgresql.ENUM(
        *NIC_LEVEL_MAPPER.keys(),
        "CUSTOM",
        name="niclevel",
        create_type=False,
    )
    niclevel_enum.create(op.get_bind(), checkfirst=True)

    # 3. Alter column back to ENUM (remove nullable=False if it was already nullable before)
    formulas_reverse_case = _build_case_expr("nic_level", reverse_when_clauses)
    op.alter_column(
        "formulas",
        "nic_level",
        existing_type=sa.String(),
        type_=niclevel_enum,
        nullable=False,
        postgresql_using=f"({formulas_reverse_case})::niclevel",
    )

    # 4. Recreate the check constraint bound to the niclevel enum
    op.create_check_constraint(
        "ck_formula_not_custom_nic",
        "formulas",
        "nic_level != 'CUSTOM'",
    )