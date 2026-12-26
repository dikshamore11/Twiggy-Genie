"""users.allergens: accept allergens beyond the dataset's seven

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-26

Product decision: users may store any allergen (normalised, case-insensitive);
dataset allergens keep their canonical names. The 7-value CHECK on users is
replaced by a size bound. Dish/order-item allergen checks are unchanged.
"""
from typing import Sequence, Union

from alembic import op

revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

KNOWN = "ARRAY['dairy','gluten','soy','peanut','tree_nut','egg','shellfish']::text[]"


def upgrade() -> None:
    op.drop_constraint(op.f('ck_users_allergens_known'), 'users', type_='check')
    op.create_check_constraint(op.f('ck_users_allergens_bounded'), 'users', 'cardinality(allergens) <= 20')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_users_allergens_bounded'), 'users', type_='check')
    # Drop values the old constraint can't hold, then restore it.
    op.execute(f"UPDATE users SET allergens = ARRAY(SELECT unnest(allergens) INTERSECT SELECT unnest({KNOWN}))")
    op.create_check_constraint(op.f('ck_users_allergens_known'), 'users', f'allergens <@ {KNOWN}')
