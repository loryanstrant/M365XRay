"""Four-role access model: one adoption group replaces the org and exec groups.

The scaffold's organisation-view group becomes the adoption group (both grant
organisation-wide views with named individuals, so an existing value keeps its
meaning). The executive-view group (totals with nobody named) has no M365 X-Ray
equivalent and is dropped. Report-access and admin groups are unchanged.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('app_config') as batch:
        batch.alter_column('org_view_group_id', new_column_name='adoption_group_id')
        batch.drop_column('exec_view_group_id')


def downgrade() -> None:
    with op.batch_alter_table('app_config') as batch:
        batch.alter_column('adoption_group_id', new_column_name='org_view_group_id')
        batch.add_column(sa.Column('exec_view_group_id', sa.Text(), nullable=True))
