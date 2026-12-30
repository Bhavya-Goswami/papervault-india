"""initial papers table"""
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade():
    op.create_table(
        "papers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("board", sa.String(32)), sa.Column("examination", sa.String(128)),
        sa.Column("class_level", sa.Integer), sa.Column("subject", sa.String(128)),
        sa.Column("year", sa.Integer), sa.Column("medium", sa.String(32)),
        sa.Column("examination_type", sa.String(32)), sa.Column("document_type", sa.String(48)),
        sa.Column("source_name", sa.String(128)), sa.Column("source_domain", sa.String(256)),
        sa.Column("source_page_url", sa.String(1024)), sa.Column("pdf_url", sa.String(2048), nullable=False),
        sa.Column("file_type", sa.String(16)), sa.Column("extracted_text", sa.Text()),
        sa.Column("is_scanned", sa.Boolean(), server_default=sa.false()), sa.Column("page_count", sa.Integer()),
        sa.Column("verification_status", sa.String(32), server_default="discovered"),
        sa.Column("first_discovered_at", sa.DateTime(timezone=True)), sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("content_hash", sa.String(64)), sa.Column("normalized_url", sa.String(2048), nullable=False, unique=True),
    )
    for col in ("board", "class_level", "subject", "year", "document_type", "verification_status", "content_hash", "normalized_url"):
        op.create_index(f"ix_papers_{col}", "papers", [col])


def downgrade():
    op.drop_table("papers")
