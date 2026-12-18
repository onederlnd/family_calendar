"""school hours, the school year, and days off picked by hand

Revision ID: b2d4f6a8c0e1
Revises: a9c3e5f7b1d2
Create Date: 2026-12-18 16:05:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b2d4f6a8c0e1'
down_revision: Union[str, None] = 'a9c3e5f7b1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('school_calendar') as batch:
        batch.add_column(sa.Column('day_from', sa.String(length=5), server_default='', nullable=False))
        batch.add_column(sa.Column('day_until', sa.String(length=5), server_default='', nullable=False))
        batch.add_column(sa.Column('first_day', sa.Date(), nullable=True))
        batch.add_column(sa.Column('last_day', sa.Date(), nullable=True))
    op.create_table(
        'school_picked_off',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('calendar_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('member_id', sa.Integer(), nullable=True),
        sa.Column('reason', sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(['calendar_id'], ['school_calendar.id'], name='fk_school_picked_off_calendar_id', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['member_id'], ['member.id'], name='fk_school_picked_off_member_id', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_school_picked_off_calendar_id', 'school_picked_off', ['calendar_id'])


def downgrade() -> None:
    op.drop_index('ix_school_picked_off_calendar_id', 'school_picked_off')
    op.drop_table('school_picked_off')
    with op.batch_alter_table('school_calendar') as batch:
        for col in ('last_day', 'first_day', 'day_until', 'day_from'):
            batch.drop_column(col)
