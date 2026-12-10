"""OneDrive accounts: key on Site Id, Site URL becomes optional.

Usage reports may blank ``Site URL``, so ``onedrive_accounts`` is keyed on the site
collection GUID (``site_id``); the URL is filled from ``sites`` when known. Self-contained
so the integrator can re-chain it.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Rows stored before this had a URL key and sometimes no Site Id: use the URL as the key.
    op.execute("UPDATE onedrive_accounts SET site_id = site_url WHERE site_id IS NULL")
    # Two rows can't share a key: keep one per Site Id (the next run refreshes it).
    op.execute(
        "DELETE FROM onedrive_accounts a USING onedrive_accounts b "
        "WHERE a.site_id = b.site_id AND a.ctid < b.ctid"
    )
    op.drop_constraint("onedrive_accounts_pkey", "onedrive_accounts", type_="primary")
    op.alter_column("onedrive_accounts", "site_id", existing_type=sa.Text(), nullable=False)
    op.alter_column("onedrive_accounts", "site_url", existing_type=sa.Text(), nullable=True)
    op.create_primary_key("onedrive_accounts_pkey", "onedrive_accounts", ["site_id"])


def downgrade() -> None:
    op.execute("DELETE FROM onedrive_accounts WHERE site_url IS NULL")
    op.drop_constraint("onedrive_accounts_pkey", "onedrive_accounts", type_="primary")
    op.alter_column("onedrive_accounts", "site_url", existing_type=sa.Text(), nullable=False)
    op.alter_column("onedrive_accounts", "site_id", existing_type=sa.Text(), nullable=True)
    op.create_primary_key("onedrive_accounts_pkey", "onedrive_accounts", ["site_url"])
