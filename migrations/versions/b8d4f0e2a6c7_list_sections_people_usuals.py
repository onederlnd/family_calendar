"""lists: store sections, who an item is for, and the quick-add history

Revision ID: b8d4f0e2a6c7
Revises: a7c3e9d1f2b5
Create Date: 2026-12-12 22:40:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b8d4f0e2a6c7'
down_revision: Union[str, None] = 'a7c3e9d1f2b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('family_list', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sections', sa.Boolean(), server_default=sa.false(), nullable=False))
    # Shopping lists sort by store section from the start.
    op.execute("UPDATE family_list SET sections = 1 WHERE lower(name) LIKE '%grocer%' OR lower(name) LIKE '%shop%'"
               " OR lower(name) LIKE '%store%' OR lower(name) LIKE '%market%'")
    with op.batch_alter_table('list_item', schema=None) as batch_op:
        batch_op.add_column(sa.Column('section', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('member_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_list_item_member_id'), ['member_id'], unique=False)
        batch_op.create_foreign_key('fk_list_item_member_id_member', 'member', ['member_id'], ['id'], ondelete='SET NULL')
    op.create_table(
        'list_usual',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('list_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=120), nullable=False),
        sa.Column('text', sa.String(length=120), nullable=False),
        sa.Column('uses', sa.Integer(), nullable=False),
        sa.Column('section', sa.String(length=20), nullable=True),
        sa.Column('last_used', sa.DateTime(), nullable=False),
        sa.Column('hidden', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(['list_id'], ['family_list.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('list_id', 'key', name='uq_list_usual_key'),
    )
    with op.batch_alter_table('list_usual', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_list_usual_list_id'), ['list_id'], unique=False)


def downgrade() -> None:
    op.drop_table('list_usual')
    with op.batch_alter_table('list_item', schema=None) as batch_op:
        batch_op.drop_constraint('fk_list_item_member_id_member', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_list_item_member_id'))
        batch_op.drop_column('member_id')
        batch_op.drop_column('section')
    with op.batch_alter_table('family_list', schema=None) as batch_op:
        batch_op.drop_column('sections')
