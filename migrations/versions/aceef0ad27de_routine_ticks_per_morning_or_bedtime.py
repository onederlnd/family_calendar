"""routine ticks per morning or bedtime

Revision ID: aceef0ad27de
Revises: f292743c2fff
Create Date: 2026-12-11 14:29:28.119756
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'aceef0ad27de'
down_revision: Union[str, None] = 'f292743c2fff'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _rebuild(with_period: bool) -> None:
    """SQLite can't change a primary key in place: build the new table, copy, swap."""
    cols = [
        sa.Column("step_id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
    ]
    key = ["step_id", "member_id", "day"]
    if with_period:
        cols.append(sa.Column("period", sa.String(length=10), nullable=False))
        key.append("period")
    op.create_table(
        "routine_check_new",
        *cols,
        sa.ForeignKeyConstraint(["member_id"], ["member.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["step_id"], ["routine_step.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint(*key),
    )
    if with_period:
        # Until now every step was either morning or bedtime, so that's when its ticks were.
        op.execute(
            "INSERT INTO routine_check_new (step_id, member_id, day, period) "
            "SELECT c.step_id, c.member_id, c.day, s.period FROM routine_check c JOIN routine_step s ON s.id = c.step_id"
        )
    else:
        op.execute(
            "INSERT OR IGNORE INTO routine_check_new (step_id, member_id, day) "
            "SELECT step_id, member_id, day FROM routine_check"
        )
    op.drop_table("routine_check")
    op.rename_table("routine_check_new", "routine_check")


def upgrade() -> None:
    _rebuild(with_period=True)


def downgrade() -> None:
    op.execute("UPDATE routine_step SET period = 'morning' WHERE period = 'both'")
    _rebuild(with_period=False)
