"""alarms and quick timers

Revision ID: c3e5a7b9d1f2
Revises: b2d4f6a8c0e1
Create Date: 2026-12-18 17:20:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3e5a7b9d1f2'
down_revision: Union[str, None] = 'b2d4f6a8c0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'alarm',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('at', sa.String(length=5), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('icon', sa.String(length=16), nullable=False),
        sa.Column('days', sa.String(length=20), nullable=False),
        sa.Column('once_on', sa.Date(), nullable=True),
        sa.Column('sound', sa.String(length=20), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('skip_on', sa.Date(), nullable=True),
        sa.Column('handled_on', sa.Date(), nullable=True),
        sa.Column('snooze_until', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'alarm_member',
        sa.Column('alarm_id', sa.Integer(), nullable=False),
        sa.Column('member_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['alarm_id'], ['alarm.id'], name='fk_alarm_member_alarm_id', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['member_id'], ['member.id'], name='fk_alarm_member_member_id', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('alarm_id', 'member_id'),
    )
    op.create_table(
        'alarm_timer',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=False),
        sa.Column('ends_at', sa.DateTime(), nullable=False),
        sa.Column('stopped', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('alarm_timer')
    op.drop_table('alarm_member')
    op.drop_table('alarm')
