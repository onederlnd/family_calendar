"""pet room and shop: things kids buy with stars, what the pet wears, rewards setting

Revision ID: a7c3e9d1f2b5
Revises: f5a1d2c3b4e6
Create Date: 2026-12-12 21:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa



revision: str = 'a7c3e9d1f2b5'
down_revision: Union[str, None] = 'f5a1d2c3b4e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'pet_item',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('member_id', sa.Integer(), nullable=False),
        sa.Column('item', sa.String(length=20), nullable=False),
        sa.Column('price', sa.Integer(), nullable=False),
        sa.Column('placed', sa.Boolean(), nullable=False),
        sa.Column('x', sa.Float(), nullable=False),
        sa.Column('y', sa.Float(), nullable=False),
        sa.Column('bought_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['member_id'], ['member.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('member_id', 'item', name='uq_pet_item_member_item'),
    )
    with op.batch_alter_table('pet_item', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pet_item_member_id'), ['member_id'], unique=False)
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.add_column(sa.Column('shop_closed_bedtime', sa.Boolean(), server_default=sa.true(), nullable=False))
        batch_op.add_column(sa.Column('shop_closed_school_mornings', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('member', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rewards', sa.String(length=6), server_default='stars', nullable=False))
        batch_op.add_column(sa.Column('pet_wall', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('pet_hat', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('pet_neck', sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('member', schema=None) as batch_op:
        batch_op.drop_column('pet_neck')
        batch_op.drop_column('pet_hat')
        batch_op.drop_column('pet_wall')
        batch_op.drop_column('rewards')
    with op.batch_alter_table('household', schema=None) as batch_op:
        batch_op.drop_column('shop_closed_school_mornings')
        batch_op.drop_column('shop_closed_bedtime')
    with op.batch_alter_table('pet_item', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pet_item_member_id'))
    op.drop_table('pet_item')
