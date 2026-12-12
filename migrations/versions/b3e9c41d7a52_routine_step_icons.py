"""routine step icons

Revision ID: b3e9c41d7a52
Revises: d0177151b7a9
Create Date: 2026-12-11 20:45:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.routines import suggest_icon


revision: str = 'b3e9c41d7a52'
down_revision: Union[str, None] = 'd0177151b7a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('routine_step', schema=None) as batch_op:
        batch_op.add_column(sa.Column('icon', sa.String(length=16), server_default='', nullable=False))

    # Give the steps families already have a picture that fits their name.
    conn = op.get_bind()
    for step_id, title in conn.execute(sa.text("SELECT id, title FROM routine_step")).fetchall():
        icon = suggest_icon(title)
        if icon:
            conn.execute(sa.text("UPDATE routine_step SET icon = :icon WHERE id = :id"), {"icon": icon, "id": step_id})


def downgrade() -> None:
    with op.batch_alter_table('routine_step', schema=None) as batch_op:
        batch_op.drop_column('icon')
