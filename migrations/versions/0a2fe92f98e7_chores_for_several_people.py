"""chores for several people

Revision ID: 0a2fe92f98e7
Revises: 18884de7d173
Create Date: 2026-12-11 13:46:08.836874
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0a2fe92f98e7'
down_revision: Union[str, None] = '18884de7d173'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Names for constraints SQLite created without one, so they can be found and dropped.
NAMING = {
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def upgrade() -> None:
    # 1. Who each chore is for, now possibly several people.
    op.create_table(
        "chore_member",
        sa.Column("chore_id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["chore_id"], ["chore.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["member_id"], ["member.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("chore_id", "member_id"),
    )
    op.execute("INSERT INTO chore_member (chore_id, member_id) SELECT id, assignee_id FROM chore WHERE assignee_id IS NOT NULL")

    # 2. Each day's copy records whose it is; one copy per chore, day and person.
    with op.batch_alter_table("chore_instance", naming_convention=NAMING) as batch_op:
        batch_op.add_column(sa.Column("member_id", sa.Integer(), nullable=True))
        batch_op.drop_constraint("uq_chore_instance_chore_id", type_="unique")  # the old (chore_id, day)
        batch_op.create_unique_constraint("uq_chore_instance_chore_day_member", ["chore_id", "day", "member_id"])
        batch_op.create_foreign_key("fk_chore_instance_member_id", "member", ["member_id"], ["id"], ondelete="CASCADE")
    op.execute(
        "UPDATE chore_instance SET member_id = (SELECT assignee_id FROM chore WHERE chore.id = chore_instance.chore_id)"
    )

    # 3. The old single-person column goes.
    with op.batch_alter_table("chore", naming_convention=NAMING) as batch_op:
        batch_op.drop_constraint("fk_chore_assignee_id_member", type_="foreignkey")
        batch_op.drop_column("assignee_id")


def downgrade() -> None:
    with op.batch_alter_table("chore") as batch_op:
        batch_op.add_column(sa.Column("assignee_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("fk_chore_assignee_id_member", "member", ["assignee_id"], ["id"], ondelete="SET NULL")
    op.execute("UPDATE chore SET assignee_id = (SELECT MIN(member_id) FROM chore_member WHERE chore_id = chore.id)")
    op.execute(
        "DELETE FROM chore_instance WHERE member_id IS NOT NULL AND member_id != "
        "(SELECT assignee_id FROM chore WHERE chore.id = chore_instance.chore_id)"
    )
    with op.batch_alter_table("chore_instance") as batch_op:
        batch_op.drop_constraint("fk_chore_instance_member_id", type_="foreignkey")
        batch_op.drop_constraint("uq_chore_instance_chore_day_member", type_="unique")
        batch_op.create_unique_constraint("uq_chore_instance_chore_id", ["chore_id", "day"])
        batch_op.drop_column("member_id")
    op.drop_table("chore_member")
