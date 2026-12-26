"""School days off a parent unticked (the school calendar got them wrong)

Revision ID: b3d5f7a9c1e2
Revises: a2c4e6f8b0d1
Create Date: 2026-12-26 11:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b3d5f7a9c1e2'
down_revision: Union[str, None] = 'a2c4e6f8b0d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'school_skipped_day',
        sa.Column('calendar_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(['calendar_id'], ['school_calendar.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('calendar_id', 'day'),
    )


def downgrade() -> None:
    op.drop_table('school_skipped_day')
