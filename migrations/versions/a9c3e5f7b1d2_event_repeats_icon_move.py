"""repeating events, an event's picture, and moving events between Google calendars

Revision ID: a9c3e5f7b1d2
Revises: e7b3f9a1c5d8
Create Date: 2026-12-18 15:40:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9c3e5f7b1d2'
down_revision: Union[str, None] = 'e7b3f9a1c5d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('event') as batch:
        batch.add_column(sa.Column('moved_from_id', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('icon', sa.String(length=16), server_default='', nullable=False))
        batch.add_column(sa.Column('rrule', sa.String(length=500), nullable=True))
        batch.add_column(sa.Column('exdates', sa.Text(), nullable=True))
        batch.add_column(sa.Column('recurring_google_id', sa.String(length=1024), nullable=True))
        batch.add_column(sa.Column('original_start', sa.String(length=32), nullable=True))
        batch.create_foreign_key('fk_event_moved_from_id', 'google_calendar', ['moved_from_id'], ['id'], ondelete='SET NULL')
        batch.create_index('ix_event_recurring_google_id', ['recurring_google_id'])
    # Google events used to arrive as one copy per time; now a repeating event comes as one
    # event with its rule. Start each calendar's sync over so the copies are replaced.
    op.execute("UPDATE google_calendar SET sync_token = NULL")


def downgrade() -> None:
    with op.batch_alter_table('event') as batch:
        batch.drop_index('ix_event_recurring_google_id')
        batch.drop_constraint('fk_event_moved_from_id', type_='foreignkey')
        for col in ('original_start', 'recurring_google_id', 'exdates', 'rrule', 'icon', 'moved_from_id'):
            batch.drop_column(col)
