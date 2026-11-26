"""refactor nic_level from numeric to enum

Revision ID: 797171e34be5
Revises: 0714572e8309
Create Date: 2026-11-26 14:20:35.676871

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '797171e34be5'
down_revision: Union[str, Sequence[str], None] = '0714572e8309'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE formulas
        ALTER COLUMN nic_level TYPE niclevel
        USING ('MG_' || round(nic_level)::integer::text)::niclevel;
        """
    )
    op.create_check_constraint(
        "ck_formula_not_custom_nic",
        "formulas",
        "nic_level != 'CUSTOM'",
    )


def downgrade() -> None:
    op.drop_constraint("ck_formula_not_custom_nic", "formulas", type_="check")
    op.execute(
        """
        ALTER TABLE formulas
        ALTER COLUMN nic_level TYPE numeric(3, 1)
        USING (
            CASE nic_level::text
                WHEN 'HIT_35' THEN 20.0
                WHEN 'HIT_50' THEN 20.0
                ELSE replace(nic_level::text, 'MG_', '')::numeric(3, 1)
            END
        );
        """
    )
