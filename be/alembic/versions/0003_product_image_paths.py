"""Update legacy demo catalog images to the bundled per-SKU files."""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_product_image_paths"
down_revision: str | None = "0002_customer_password"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE products AS product
        SET image_url = '/products/' || product.sku || '.webp'
        FROM (VALUES
            ('keyboard', ARRAY['KB-001', 'KB-002', 'KB-003', 'KB-004', 'KB-005']),
            ('mouse', ARRAY['MS-001', 'MS-002', 'MS-003', 'MS-004', 'MS-005']),
            ('hub', ARRAY['HUB-001', 'HUB-002', 'HUB-003', 'HUB-004', 'HUB-005']),
            ('charger', ARRAY['CHG-001', 'CHG-002', 'CHG-003', 'CBL-001', 'CBL-002']),
            ('headphone', ARRAY['HP-001', 'HP-002', 'HP-003', 'HP-004', 'HP-005']),
            ('lamp', ARRAY['LMP-001', 'LMP-002', 'LMP-003', 'LMP-004', 'LMP-005']),
            ('deskmat', ARRAY['WR-001', 'WR-002', 'PAD-001', 'PAD-002', 'PAD-003']),
            ('stand', ARRAY['ST-001', 'ST-002', 'ARM-001', 'ARM-002', 'ARM-003']),
            ('webcam', ARRAY['CAM-001', 'CAM-002', 'CAM-003', 'MIC-001', 'MIC-002']),
            ('organizer', ARRAY['ORG-001', 'ORG-002', 'ORG-003', 'CLN-001', 'CLN-002'])
        ) AS legacy(category_slug, skus)
        WHERE product.sku = ANY(legacy.skus)
          AND product.image_url = '/products/cat-' || legacy.category_slug || '.webp'
        """
    )


def downgrade() -> None:
    # Keep working URLs when rolling back the Alembic revision.
    pass
