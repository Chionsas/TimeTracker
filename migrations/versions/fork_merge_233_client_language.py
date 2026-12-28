"""Rejoin the fork's client-language branch with upstream's chain at 233.

Upstream's 233 continues from 232, beside fork_merge_232_client_language,
which leaves two heads again. Same idiom as that merge: databases stamped with
it still run upstream's 233, and this no-op joins the two branches.

The next upstream release that adds migrations needs another merge with
(upstream's new head, this revision) as its parents; never edit this one.

Revision ID: fork_merge_233_client_language
Revises: 233_add_company_nano_address, fork_merge_232_client_language
"""

revision = "fork_merge_233_client_language"
down_revision = (
    "233_add_company_nano_address",
    "fork_merge_232_client_language",
)
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
