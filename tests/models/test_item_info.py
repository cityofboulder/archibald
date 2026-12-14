"""Tests for ItemInfo."""

from datetime import UTC, datetime

import pytest

from archibald.exceptions import ServiceError
from archibald.models import ItemInfo
from tests.helpers import ITEM_ID, make_item_info


class TestIsLayer:
    @pytest.mark.parametrize(
        "url,expected",
        [
            ("https://example.com/rest/services/IT/Wifi/MapServer/3", True),
            ("https://example.com/rest/services/Wifi/FeatureServer/0", True),
            ("https://example.com/rest/services/Wifi/mapserver/12/", True),
            ("https://example.com/rest/services/Wifi/MapServer/3?token=x", True),
            ("https://example.com/rest/services/Wifi/MapServer", False),
            ("https://example.com/rest/services/Wifi/ImageServer/3", False),
            ("https://example.com/apps/3", False),
            ("https://example.com/app?url=https://x.com/Wifi/MapServer/3", False),
            (None, False),
        ],
        ids=[
            "map_layer",
            "feature_layer_zero",
            "lowercase_trailing_slash",
            "query_string",
            "service",
            "image_service",
            "not_a_service",
            "layer_url_in_query_string",
            "no_url",
        ],
    )
    def test_tells_layers_from_other_items_when_url_varies(self, url, expected):
        item = make_item_info(url=url)

        assert item.is_layer is expected


class TestFromEsri:
    def test_parses_every_field_when_item_json_is_complete(self, item_json):
        result = ItemInfo._from_esri(item_json)

        assert result == ItemInfo(
            id=ITEM_ID,
            title="Wifi Coverage",
            type="Map Service",
            type_keywords=("ArcGIS Server", "Data", "Map Service"),
            url="https://example.com/arcgis/rest/services/IT/Wifi/MapServer",
            owner="publisher",
            access="public",
            snippet="The coverage area of the public Wi-Fi network.",
            description="Free public Wi-Fi.\n\nMore here.",
            tags=("IT", "WiFi"),
            access_information=None,
            license_info=None,
            classification=None,
            score_completeness=78,
            categories=("/Categories/Utilities",),
            created=datetime(2023, 12, 21, 22, 54, 45, 820000, tzinfo=UTC),
            modified=datetime(2023, 12, 21, 23, 0, 56, 295000, tzinfo=UTC),
        )

    @pytest.mark.parametrize("value", [None, ""], ids=["null", "empty_string"])
    def test_url_is_none_when_unset(self, item_json, value):
        item_json["url"] = value

        result = ItemInfo._from_esri(item_json)

        assert result.url is None

    @pytest.mark.parametrize(
        "tags,expected",
        [([""], ()), (["", "IT", ""], ("IT",))],
        ids=["only_empty", "mixed"],
    )
    def test_drops_empty_tags_when_tags_contain_empty_strings(
        self, item_json, tags, expected
    ):
        item_json["tags"] = tags

        result = ItemInfo._from_esri(item_json)

        assert result.tags == expected

    @pytest.mark.parametrize(
        "key,attr",
        [
            ("typeKeywords", "type_keywords"),
            ("tags", "tags"),
            ("categories", "categories"),
        ],
        ids=["type_keywords", "tags", "categories"],
    )
    def test_list_field_is_empty_when_value_is_null(self, item_json, key, attr):
        item_json[key] = None

        result = ItemInfo._from_esri(item_json)

        assert getattr(result, attr) == ()

    def test_raises_service_error_naming_keys_when_required_keys_are_missing(
        self, item_json
    ):
        del item_json["title"], item_json["created"]

        with pytest.raises(
            ServiceError,
            match=r"Item JSON is missing required keys \['created', 'title'\]",
        ) as excinfo:
            ItemInfo._from_esri(item_json)

        assert excinfo.value.code == -1
        assert excinfo.value.raw_response is item_json
