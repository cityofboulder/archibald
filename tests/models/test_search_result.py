"""Tests for SearchResult."""

from dataclasses import fields

from archibald.models import ItemInfo, SearchResult
from tests.helpers import make_item_info


class TestToFrame:
    def test_returns_one_row_per_item_in_order_when_items_found(self):
        items = (make_item_info(title="Trails"), make_item_info(title="Parks"))

        result = SearchResult(items=items, total=2).to_frame()

        assert result.to_dict("records") == [vars(item) for item in items]

    def test_has_a_column_per_item_field_when_no_items_found(self):
        result = SearchResult(items=(), total=0).to_frame()

        assert list(result.columns) == [field.name for field in fields(ItemInfo)]
