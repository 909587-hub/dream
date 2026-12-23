"""skill runs

Revision ID: 7f3c9a1b2d4e
Revises: 14950c51f4bc
Create Date: 2026-12-22 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7f3c9a1b2d4e"
down_revision: str | Sequence[str] | None = "14950c51f4bc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "skill_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("job_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("skill", sa.String(length=32), nullable=False),
        sa.Column("skill_version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("artifact_version", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", name="uq_skill_run_job"),
    )
    with op.batch_alter_table("skill_runs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_skill_runs_job_id"), ["job_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_skill_runs_project_id"), ["project_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_skill_runs_skill"), ["skill"], unique=False)
        batch_op.create_index(batch_op.f("ix_skill_runs_status"), ["status"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("skill_runs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_skill_runs_status"))
        batch_op.drop_index(batch_op.f("ix_skill_runs_skill"))
        batch_op.drop_index(batch_op.f("ix_skill_runs_project_id"))
        batch_op.drop_index(batch_op.f("ix_skill_runs_job_id"))
    op.drop_table("skill_runs")
