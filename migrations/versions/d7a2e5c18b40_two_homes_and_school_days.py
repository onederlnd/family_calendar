"""two-home schedules, school calendars, school-days-only routine steps

Revision ID: d7a2e5c18b40
Revises: c4f1a8e2d930
Create Date: 2026-12-12 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd7a2e5c18b40'
down_revision: Union[str, None] = 'c4f1a8e2d930'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'home_plan',
        sa.Column('member_id', sa.Integer(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('home1', sa.String(length=20), nullable=False),
        sa.Column('home2', sa.String(length=20), nullable=False),
        sa.Column('pattern', sa.String(length=10), nullable=False),
        sa.Column('start', sa.Date(), nullable=False),
        sa.Column('handoff', sa.String(length=5), nullable=False),
        sa.Column('custom', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['member_id'], ['member.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('member_id'),
    )
    op.create_table(
        'school_calendar',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('household_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('url', sa.String(length=500), nullable=False),
        sa.Column('fetched_at', sa.DateTime(), nullable=True),
        sa.Column('failed', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['household_id'], ['household.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'school_calendar_member',
        sa.Column('calendar_id', sa.Integer(), nullable=False),
        sa.Column('member_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['calendar_id'], ['school_calendar.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['member_id'], ['member.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('calendar_id', 'member_id'),
    )
    op.create_table(
        'school_day_off',
        sa.Column('calendar_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('reason', sa.String(length=120), nullable=False),
        sa.ForeignKeyConstraint(['calendar_id'], ['school_calendar.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('calendar_id', 'day'),
    )
    with op.batch_alter_table('routine_step', schema=None) as batch_op:
        batch_op.add_column(sa.Column('school_days_only', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('routine_step', schema=None) as batch_op:
        batch_op.drop_column('school_days_only')
    op.drop_table('school_day_off')
    op.drop_table('school_calendar_member')
    op.drop_table('school_calendar')
    op.drop_table('home_plan')
