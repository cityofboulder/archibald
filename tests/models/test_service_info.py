"""Tests for ServiceInfo."""

import pytest

from archibald.models import ServiceInfo
from tests.helpers import REST_SERVICES_URL


class TestFromEsri:
    @pytest.mark.parametrize(
        "entry,expected",
        [
            (
                {"name": "Address_Locator2", "type": "GeocodeServer"},
                ServiceInfo(
                    name="Address_Locator2",
                    type="GeocodeServer",
                    folder=None,
                    url=f"{REST_SERVICES_URL}/Address_Locator2/GeocodeServer",
                ),
            ),
            (
                {"name": "osmp/TrailsNEW", "type": "MapServer"},
                ServiceInfo(
                    name="osmp/TrailsNEW",
                    type="MapServer",
                    folder="osmp",
                    url=f"{REST_SERVICES_URL}/osmp/TrailsNEW/MapServer",
                ),
            ),
        ],
        ids=["root", "in_folder"],
    )
    def test_returns_service_info_when_entry_is_listed(self, entry, expected):
        result = ServiceInfo._from_esri(entry, REST_SERVICES_URL)

        assert result == expected

    def test_builds_url_on_requested_root_when_entry_has_its_own_url(self):
        entry = {
            "name": "Trails",
            "type": "FeatureServer",
            "url": "https://other.example.com/ArcGIS/rest/services/Trails/FeatureServer",
        }

        result = ServiceInfo._from_esri(entry, REST_SERVICES_URL)

        assert result.url == f"{REST_SERVICES_URL}/Trails/FeatureServer"
