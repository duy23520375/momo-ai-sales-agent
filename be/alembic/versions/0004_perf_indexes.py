"""Add composite indexes for admin dashboard, order lookups, and chat traces."""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_perf_indexes"
down_revision: str | None = "0003_product_image_paths"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_chat_sessions_updated_at", "chat_sessions", ["updated_at"], unique=False)
    op.create_index("ix_chat_sessions_customer_id", "chat_sessions", ["customer_id"], unique=False)
    op.create_index(
        "ix_chat_messages_session_role", "chat_messages", ["session_id", "role"], unique=False
    )
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"], unique=False)
    op.create_index("ix_orders_payment_status", "orders", ["payment_status"], unique=False)
    op.create_index("ix_tickets_kind_status", "tickets", ["kind", "status"], unique=False)
    op.create_index("ix_tickets_order_code", "tickets", ["order_code"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_tickets_order_code", table_name="tickets")
    op.drop_index("ix_tickets_kind_status", table_name="tickets")
    op.drop_index("ix_orders_payment_status", table_name="orders")
    op.drop_index("ix_orders_customer_id", table_name="orders")
    op.drop_index("ix_chat_messages_session_role", table_name="chat_messages")
    op.drop_index("ix_chat_sessions_customer_id", table_name="chat_sessions")
    op.drop_index("ix_chat_sessions_updated_at", table_name="chat_sessions")
