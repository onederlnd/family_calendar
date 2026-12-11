"""guests screen: one good to know note

Revision ID: 50cb79be21a9
Revises: ffce03a414f8
Create Date: 2026-12-11 17:58:28.198594
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '50cb79be21a9'
down_revision: Union[str, None] = 'ffce03a414f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_SECTIONS = [("welcome_message", None), ("where_things", "Where things are"),
                ("how_things", "How things work"), ("pet_notes", "Pets")]


def upgrade() -> None:
    # Merge the four old Welcome screen boxes into one note, so nothing typed is lost.
    with op.batch_alter_table("household", schema=None) as batch_op:
        batch_op.add_column(sa.Column("good_to_know", sa.Text(), nullable=True))
    conn = op.get_bind()
    cols = ", ".join(c for c, _ in OLD_SECTIONS)
    for row in conn.execute(sa.text(f"SELECT id, {cols} FROM household")).fetchall():
        parts = []
        for (_, heading), value in zip(OLD_SECTIONS, row[1:]):
            if value and value.strip():
                parts.append(f"{heading}:\n{value.strip()}" if heading else value.strip())
        if parts:
            conn.execute(sa.text("UPDATE household SET good_to_know = :t WHERE id = :id"),
                         {"t": "\n\n".join(parts), "id": row[0]})
    with op.batch_alter_table("household", schema=None) as batch_op:
        for col, _ in OLD_SECTIONS:
            batch_op.drop_column(col)
    op.drop_table("guest_note")


def downgrade() -> None:
    op.create_table(
        "guest_note",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=True),
        sa.Column("text", sa.String(length=500), nullable=False),
        sa.Column("seen", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["household_id"], ["household.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("household", schema=None) as batch_op:
        for col, _ in OLD_SECTIONS:
            batch_op.add_column(sa.Column(col, sa.Text(), nullable=True))
    # The merged note goes back as the "where things are" box.
    op.execute("UPDATE household SET where_things = good_to_know")
    with op.batch_alter_table("household", schema=None) as batch_op:
        batch_op.drop_column("good_to_know")
