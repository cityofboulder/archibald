"""Tests for LocatedItem."""

import pytest
from shapely.geometry import Point

from archibald.exceptions import MissingGeometryError
from archibald.models.located_item import LocatedItem


class TestToShapely:
    def test_returns_point_when_item_has_a_location(self):
        item = LocatedItem(x=-105.28, y=40.02, crs=4326)

        result = item.to_shapely()

        assert result == Point(-105.28, 40.02)

    def test_raises_missing_geometry_error_when_no_location(self):
        item = LocatedItem(x=None, y=None, crs=4326)

        with pytest.raises(MissingGeometryError, match="LocatedItem has no location"):
            item.to_shapely()
