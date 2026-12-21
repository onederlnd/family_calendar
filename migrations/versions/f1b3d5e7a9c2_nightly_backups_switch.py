"""A switch for nightly backups (setup wizard, Parents -> App)

Revision ID: f1b3d5e7a9c2
Revises: e7a9c1d3f5b2
Create Date: 2026-12-21 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f1b3d5e7a9c2'
down_revision: Union[str, None] = 'e7a9c1d3f5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('household') as batch:
        batch.add_column(sa.Column('nightly_backups', sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table('household') as batch:
        batch.drop_column('nightly_backups')
