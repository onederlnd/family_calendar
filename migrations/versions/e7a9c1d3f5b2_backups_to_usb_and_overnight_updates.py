"""Backups to a USB stick and overnight updates (Parents -> App)

Revision ID: e7a9c1d3f5b2
Revises: d5f7b9c1e3a4
Create Date: 2026-12-21 17:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e7a9c1d3f5b2'
down_revision: Union[str, None] = 'd5f7b9c1e3a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('household') as batch:
        batch.add_column(sa.Column('backup_to_usb', sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column('auto_update', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('household') as batch:
        batch.drop_column('auto_update')
        batch.drop_column('backup_to_usb')
