"""allow zero bottles_pumped on canceled pump logs

Revision ID: 238faed6196e
Revises: 11ab02d4960b
Create Date: 2026-12-02 09:56:27.763952

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '238faed6196e'
down_revision: Union[str, Sequence[str], None] = '11ab02d4960b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_pump_log_valid_readings", "pump_logs", type_="check")
    op.create_check_constraint(
        "ck_pump_log_valid_readings",
        "pump_logs",
        "(pumped_at IS NULL) OR (ending_ml IS NOT NULL AND bottles_pumped IS NOT NULL AND bottles_pumped >= 0 AND ending_ml <= starting_ml AND ending_ml >= 0)",
    )


def downgrade() -> None:
    op.execute("DELETE FROM pump_logs WHERE bottles_pumped = 0;")
    op.drop_constraint("ck_pump_log_valid_readings", "pump_logs", type_="check")
    op.create_check_constraint(
        "ck_pump_log_valid_readings",
        "pump_logs",
        "(pumped_at IS NULL) OR (ending_ml IS NOT NULL AND bottles_pumped IS NOT NULL AND bottles_pumped > 0 AND ending_ml <= starting_ml AND ending_ml >= 0)",
    )

