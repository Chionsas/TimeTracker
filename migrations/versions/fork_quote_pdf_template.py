"""Add settings.quote_pdf_template: the HTML template quotes print with.

Revision ID: fork_quote_pdf_template
Revises: fork_merge_233_client_language
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "fork_quote_pdf_template"
down_revision = "fork_merge_233_client_language"
branch_labels = None
depends_on = None


def _has_column(table_name, column_name):
    return column_name in {c["name"] for c in inspect(op.get_bind()).get_columns(table_name)}


def upgrade():
    if not _has_column("settings", "quote_pdf_template"):
        op.add_column(
            "settings", sa.Column("quote_pdf_template", sa.String(length=64), nullable=False, server_default="visual")
        )


def downgrade():
    if _has_column("settings", "quote_pdf_template"):
        op.drop_column("settings", "quote_pdf_template")
