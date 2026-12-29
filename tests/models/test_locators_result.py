"""Tests for models.locators_result."""

import json
from dataclasses import asdict

from pydantic import TypeAdapter

from archibald.models.locators_result import LocatorsResult


class TestToFrame:
    def test_returns_one_row_per_locator_in_order_when_locators_listed(
        self, locators_result
    ):
        result = locators_result.to_frame()

        assert result["name"].tolist() == ["City Locator", "World"]
        assert result["url"].tolist() == [item.url for item in locators_result.items]
        assert result["item_id"].isna().tolist() == [False, True]
        assert result["item_id"].iloc[0] == "02a85862b3fe4ef5b8c8ef9ea33566de"

    def test_has_a_column_per_locator_field_when_none_listed(self):
        result = LocatorsResult(items=()).to_frame()

        assert result.empty
        assert list(result.columns) == ["name", "url", "item_id"]


class TestJson:
    def test_has_every_field_when_dumped_to_json(self, locators_result):
        result = json.loads(TypeAdapter(LocatorsResult).dump_json(locators_result))

        assert result == {"items": [asdict(item) for item in locators_result.items]}

    def test_schema_lists_every_field_when_generated(self):
        result = TypeAdapter(LocatorsResult).json_schema(mode="serialization")

        assert list(result["properties"]) == ["items"]
        assert list(result["$defs"]["LocatorInfo"]["properties"]) == [
            "name",
            "url",
            "item_id",
        ]
