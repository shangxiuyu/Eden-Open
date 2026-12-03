"""add miniprogram in-app orders table

Revision ID: e3b7a1c9d2f4
Revises: c2d4e6f8a0b1
"""

from alembic import op
import sqlalchemy as sa


revision = "e3b7a1c9d2f4"
down_revision = "c2d4e6f8a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "miniprogram_orders",
        sa.Column("order_id", sa.String(), nullable=False),
        sa.Column("app_id", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.String(), nullable=False),
        sa.Column("payee_user_id", sa.String(), nullable=False),
        sa.Column("out_trade_no", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("developer_amount", sa.Integer(), nullable=False),
        sa.Column("platform_fee", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(), nullable=False, server_default="PENDING"),
        sa.Column("idempotency_key", sa.String(), nullable=True),
        sa.Column("extra_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column("txn_id", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("order_id"),
        sa.UniqueConstraint(
            "app_id",
            "out_trade_no",
            name="uq_miniprogram_orders_app_out_trade",
        ),
    )
    op.create_index(
        "ix_miniprogram_orders_app_id",
        "miniprogram_orders",
        ["app_id"],
    )
    op.create_index(
        "ix_miniprogram_orders_tenant_id",
        "miniprogram_orders",
        ["tenant_id"],
    )
    op.create_index(
        "ix_miniprogram_orders_payee_user_id",
        "miniprogram_orders",
        ["payee_user_id"],
    )
    op.create_index(
        "ix_miniprogram_orders_out_trade_no",
        "miniprogram_orders",
        ["out_trade_no"],
    )


def downgrade() -> None:
    op.drop_index("ix_miniprogram_orders_out_trade_no", table_name="miniprogram_orders")
    op.drop_index("ix_miniprogram_orders_payee_user_id", table_name="miniprogram_orders")
    op.drop_index("ix_miniprogram_orders_tenant_id", table_name="miniprogram_orders")
    op.drop_index("ix_miniprogram_orders_app_id", table_name="miniprogram_orders")
    op.drop_table("miniprogram_orders")
