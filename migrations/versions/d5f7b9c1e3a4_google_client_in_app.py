"""Google sign-in credentials saved in the app

Revision ID: d5f7b9c1e3a4
Revises: c3e5a7b9d1f2
Create Date: 2026-12-20 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5f7b9c1e3a4'
down_revision: Union[str, None] = 'c3e5a7b9d1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('household') as batch:
        batch.add_column(sa.Column('google_client_id', sa.String(length=200), nullable=True))
        batch.add_column(sa.Column('google_client_secret_enc', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('household') as batch:
        batch.drop_column('google_client_secret_enc')
        batch.drop_column('google_client_id')
