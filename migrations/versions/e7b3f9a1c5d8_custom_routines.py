"""routines the family makes besides morning and bedtime

Revision ID: e7b3f9a1c5d8
Revises: d4a8c2e6f1b3
Create Date: 2026-12-14 02:15:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e7b3f9a1c5d8'
down_revision: Union[str, None] = 'd4a8c2e6f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Morning and bedtime steps keep their period ("morning", "bedtime", "both"); steps of a new
    # routine use its key, "r<id>", so nothing existing has to change.
    op.create_table(
        'routine',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('household_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=30), nullable=False),
        sa.Column('icon', sa.String(length=16), server_default='', nullable=False),
        sa.Column('from_time', sa.String(length=5), nullable=False),
        sa.Column('until_time', sa.String(length=5), nullable=False),
        sa.Column('days', sa.String(length=10), server_default='every', nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['household_id'], ['household.id'], name='fk_routine_household_id', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    op.drop_table('routine')
