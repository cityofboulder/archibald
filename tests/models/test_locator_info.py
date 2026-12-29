"""Tests for models.locator_info."""

import pytest

from archibald.exceptions import ServiceError
from archibald.models.locator_info import LocatorInfo
from tests.helpers import REST_SERVICES_URL


class TestFromEsri:
    def test_reads_name_url_and_item_id_when_entry_is_complete(self, locator_json):
        result = LocatorInfo._from_esri(locator_json)

        assert result == LocatorInfo(
            name="City Locator",
            url=f"{REST_SERVICES_URL}/locators/City/GeocodeServer",
            item_id="02a85862b3fe4ef5b8c8ef9ea33566de",
        )

    def test_item_id_is_none_when_entry_has_none(self, locator_json):
        del locator_json["itemId"]

        result = LocatorInfo._from_esri(locator_json)

        assert result.item_id is None

    def test_raises_service_error_naming_keys_when_required_keys_are_missing(
        self, locator_json
    ):
        del locator_json["name"], locator_json["url"]

        with pytest.raises(
            ServiceError,
            match=r"Locator JSON is missing required keys \['name', 'url'\]",
        ) as excinfo:
            LocatorInfo._from_esri(locator_json)

        assert excinfo.value.code == -1
        assert excinfo.value.raw_response is locator_json
