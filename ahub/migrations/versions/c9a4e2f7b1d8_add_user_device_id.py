"""add users.device_id so an account belongs to a device, not to a typed name

Revision ID: c9a4e2f7b1d8
Revises: b7e5c9a1f3d2

The product's identity was always meant to be the device -- `device_onboard`
says so in a comment -- but the lookup keyed on the username the user typed.
That made a display name a password: whoever guessed it was handed the
account's token and its balance, and because accounts were created per name,
a fresh name also meant a fresh 100,000 Token gift.

`device_id` holds a sha256 of this device's key, never the key itself. NULL
means "onboarded before device keys existed": those rows are still reachable by
name, and get bound the first time the device that owns them onboards again.

The unique index is plain rather than partial because SQLite treats NULLs as
distinct, so any number of unbound rows coexist while two devices can never
share one key.
"""

from alembic import op
import sqlalchemy as sa


revision = "c9a4e2f7b1d8"
down_revision = "b7e5c9a1f3d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("device_id", sa.String(), nullable=True))
        batch.create_index("ix_users_device_id", ["device_id"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_device_id")
        batch.drop_column("device_id")
