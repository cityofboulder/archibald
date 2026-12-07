"""Tests for ExtentResult."""

import pytest
from shapely.geometry import Polygon

from archibald.models import ExtentResult


class TestToShapely:
    def test_returns_box_of_bounds_when_extent_has_bounds(self):
        extent = ExtentResult(1.0, 2.0, 3.0, 4.0, crs=3857, count=5)

        result = extent.to_shapely()

        assert result.bounds == (1.0, 2.0, 3.0, 4.0)

    @pytest.mark.parametrize(
        "bounds",
        [(None, None, None, None), (1.0, 2.0, None, 4.0)],
        ids=["all_none", "one_none"],
    )
    def test_returns_empty_polygon_when_any_bound_is_none(self, bounds):
        extent = ExtentResult(*bounds, crs=3857, count=0)

        result = extent.to_shapely()

        assert result == Polygon()
