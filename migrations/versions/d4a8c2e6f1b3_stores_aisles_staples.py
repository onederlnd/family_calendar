"""stores with aisle numbers, and staples on the grocery list

Revision ID: d4a8c2e6f1b3
Revises: c1e5a7f3b9d2
Create Date: 2026-12-13 19:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4a8c2e6f1b3'
down_revision: Union[str, None] = 'c1e5a7f3b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'store',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('household_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['household_id'], ['household.id'], name='fk_store_household_id', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'store_aisle',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('store_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('key', sa.String(length=120), nullable=False),
        sa.Column('text', sa.String(length=120), nullable=False),
        sa.Column('aisle', sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(['store_id'], ['store.id'], name='fk_store_aisle_store_id', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('store_id', 'kind', 'key', name='uq_store_aisle'),
    )
    with op.batch_alter_table('store_aisle', schema=None) as batch_op:
        batch_op.create_index('ix_store_aisle_store_id', ['store_id'], unique=False)
    with op.batch_alter_table('family_list', schema=None) as batch_op:
        batch_op.add_column(sa.Column('store_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_family_list_store_id', 'store', ['store_id'], ['id'], ondelete='SET NULL')
    with op.batch_alter_table('list_usual', schema=None) as batch_op:
        batch_op.add_column(sa.Column('staple', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('list_usual', schema=None) as batch_op:
        batch_op.drop_column('staple')
    with op.batch_alter_table('family_list', schema=None) as batch_op:
        batch_op.drop_constraint('fk_family_list_store_id', type_='foreignkey')
        batch_op.drop_column('store_id')
    with op.batch_alter_table('store_aisle', schema=None) as batch_op:
        batch_op.drop_index('ix_store_aisle_store_id')
    op.drop_table('store_aisle')
    op.drop_table('store')
