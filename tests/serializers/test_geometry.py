"""Tests for serializers._geometry."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest
import shapely
from pyproj import CRS
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
)

from archibald.exceptions import InvalidParameterError, ServiceError
from archibald.serializers._geometry import (
    convert_sr,
    crs_to_sr,
    envelope_to_esri,
    esri_geometry_type,
    geometry_from_esri,
    geometry_to_esri,
    parse_geometry,
    read_geometry,
    sr_param,
)
from tests.helpers import TRANSPORTATION_WKT


class TestNullInputs:
    @pytest.mark.parametrize(
        "value",
        [None, float("nan"), math.nan, pd.NA],
        ids=["none", "float-nan", "math-nan", "pd-na"],
    )
    def test_returns_none_for_null_input(self, value):
        assert geometry_to_esri(value) is None


class TestUnsupportedType:
    def test_raises_for_geometry_collection(self):
        gc = GeometryCollection([Point(0, 0)])

        with pytest.raises(InvalidParameterError):
            geometry_to_esri(gc)

    def test_raises_message_contains_type_name(self):
        gc = GeometryCollection([Point(0, 0)])

        with pytest.raises(InvalidParameterError, match="GeometryCollection"):
            geometry_to_esri(gc)


class TestPoint:
    @pytest.mark.parametrize(
        ("geom", "expected"),
        [
            (Point(1.0, 2.0), {"x": 1.0, "y": 2.0}),
            (Point(1.0, 2.0, 3.0), {"x": 1.0, "y": 2.0, "z": 3.0}),
        ],
        ids=["2d", "3d"],
    )
    def test_output_shape(self, geom, expected):
        assert geometry_to_esri(geom) == expected

    @pytest.mark.parametrize(
        ("geom", "forbidden_key"),
        [
            (Point(1.0, 2.0), "z"),
            (Point(1.0, 2.0), "hasZ"),
            (
                Point(1.0, 2.0, 3.0),
                "hasZ",
            ),  # Point uses 'z' directly; hasZ never present
        ],
        ids=["2d-no-z", "2d-no-hasZ", "3d-no-hasZ"],
    )
    def test_forbidden_keys_absent(self, geom, forbidden_key):
        assert forbidden_key not in geometry_to_esri(geom)


class TestMultiPoint:
    @pytest.mark.parametrize(
        ("geom", "expected"),
        [
            (
                MultiPoint([(0.0, 0.0), (1.0, 1.0)]),
                {"points": [[0.0, 0.0], [1.0, 1.0]]},
            ),
            (
                MultiPoint([(0.0, 0.0, 5.0), (1.0, 1.0, 6.0)]),
                {"points": [[0.0, 0.0, 5.0], [1.0, 1.0, 6.0]], "hasZ": True},
            ),
        ],
        ids=["2d", "3d"],
    )
    def test_output_shape(self, geom, expected):
        assert geometry_to_esri(geom) == expected


class TestLineString:
    @pytest.mark.parametrize(
        ("geom", "expected"),
        [
            (
                LineString([(0.0, 0.0), (1.0, 1.0)]),
                {"paths": [[[0.0, 0.0], [1.0, 1.0]]]},
            ),
            (
                LineString([(0.0, 0.0, 1.0), (1.0, 1.0, 2.0)]),
                {"paths": [[[0.0, 0.0, 1.0], [1.0, 1.0, 2.0]]], "hasZ": True},
            ),
        ],
        ids=["2d", "3d"],
    )
    def test_output_shape(self, geom, expected):
        assert geometry_to_esri(geom) == expected


class TestMultiLineString:
    @pytest.mark.parametrize(
        ("geom", "expected"),
        [
            (
                MultiLineString([[(0.0, 0.0), (1.0, 0.0)], [(0.0, 1.0), (1.0, 1.0)]]),
                {"paths": [[[0.0, 0.0], [1.0, 0.0]], [[0.0, 1.0], [1.0, 1.0]]]},
            ),
            (
                MultiLineString([[(0.0, 0.0, 1.0), (1.0, 0.0, 2.0)]]),
                {"paths": [[[0.0, 0.0, 1.0], [1.0, 0.0, 2.0]]], "hasZ": True},
            ),
        ],
        ids=["2d", "3d"],
    )
    def test_output_shape(self, geom, expected):
        assert geometry_to_esri(geom) == expected


class TestPolygon:
    @pytest.mark.parametrize(
        ("holes", "expected_ring_count"),
        [
            ([], 1),
            ([[(0.2, 0.2), (0.4, 0.2), (0.4, 0.4), (0.2, 0.4)]], 2),
            (
                [
                    [(0.1, 0.1), (0.2, 0.1), (0.2, 0.2), (0.1, 0.2)],
                    [(0.5, 0.5), (0.6, 0.5), (0.6, 0.6), (0.5, 0.6)],
                ],
                3,
            ),
        ],
        ids=["no-holes", "one-hole", "two-holes"],
    )
    def test_ring_count_by_hole_count(self, holes, expected_ring_count):
        exterior = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]

        result = geometry_to_esri(Polygon(exterior, holes))

        assert isinstance(result, dict)
        assert len(result["rings"]) == expected_ring_count

    def test_ring_0_is_exterior(self):
        exterior = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        hole = [(0.2, 0.2), (0.4, 0.2), (0.4, 0.4), (0.2, 0.4)]

        result = geometry_to_esri(Polygon(exterior, [hole]))

        # Exterior ring spans from x=0 to x=1; hole ring stays within (0.2–0.4)
        assert isinstance(result, dict)
        assert 0.0 in {c[0] for c in result["rings"][0]}
        assert 1.0 in {c[0] for c in result["rings"][0]}
        assert 0.0 not in {c[0] for c in result["rings"][1]}

    @pytest.mark.parametrize(
        ("geom", "expect_has_z"),
        [
            (Polygon([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]), False),
            (
                Polygon(
                    [
                        (0.0, 0.0, 1.0),
                        (1.0, 0.0, 1.0),
                        (1.0, 1.0, 1.0),
                        (0.0, 1.0, 1.0),
                    ]
                ),
                True,
            ),
        ],
        ids=["2d", "3d"],
    )
    def test_has_z_flag(self, geom, expect_has_z):
        result = geometry_to_esri(geom)

        assert isinstance(result, dict)
        if expect_has_z:
            assert result["hasZ"] is True
        else:
            assert "hasZ" not in result


class TestMultiPolygon:
    @pytest.mark.parametrize(
        ("parts", "expected_ring_count"),
        [
            (
                [
                    Polygon([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]),
                    Polygon([(2.0, 0.0), (3.0, 0.0), (3.0, 1.0), (2.0, 1.0)]),
                ],
                2,
            ),
            (
                [
                    Polygon(
                        [(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)],
                        [[(0.5, 0.5), (1.0, 0.5), (1.0, 1.0), (0.5, 1.0)]],
                    ),
                    Polygon(
                        [(3.0, 0.0), (5.0, 0.0), (5.0, 2.0), (3.0, 2.0)],
                        [[(3.5, 0.5), (4.0, 0.5), (4.0, 1.0), (3.5, 1.0)]],
                    ),
                ],
                4,
            ),
        ],
        ids=["two-parts-no-holes", "two-parts-with-holes"],
    )
    def test_ring_count(self, parts, expected_ring_count):
        result = geometry_to_esri(MultiPolygon(parts))

        assert isinstance(result, dict)
        assert len(result["rings"]) == expected_ring_count

    @pytest.mark.parametrize(
        ("geom", "expect_has_z"),
        [
            (
                MultiPolygon(
                    [Polygon([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])]
                ),
                False,
            ),
            (
                MultiPolygon(
                    [
                        Polygon(
                            [
                                (0.0, 0.0, 1.0),
                                (1.0, 0.0, 1.0),
                                (1.0, 1.0, 1.0),
                                (0.0, 1.0, 1.0),
                            ]
                        )
                    ]
                ),
                True,
            ),
        ],
        ids=["2d", "3d"],
    )
    def test_has_z_flag(self, geom, expect_has_z):
        result = geometry_to_esri(geom)

        assert isinstance(result, dict)
        if expect_has_z:
            assert result["hasZ"] is True
        else:
            assert "hasZ" not in result


class TestConvertSr:
    @pytest.mark.parametrize(
        ("sr", "direction", "expected"),
        [
            (2876, "to_esri", {"wkid": 2876}),
            ("2876", "to_esri", {"wkid": 2876}),
            (" 2876 ", "to_esri", {"wkid": 2876}),
            (TRANSPORTATION_WKT, "to_esri", {"wkt": TRANSPORTATION_WKT}),
            ({"wkid": 2876, "latestWkid": 2876}, "from_esri", 2876),
            ({"wkid": 102653, "latestWkid": 2231}, "from_esri", 2231),
            ({"wkid": 2876}, "from_esri", 2876),
            ({"wkt": TRANSPORTATION_WKT}, "from_esri", TRANSPORTATION_WKT),
            ({"wkt2": TRANSPORTATION_WKT}, "from_esri", TRANSPORTATION_WKT),
            ({}, "from_esri", None),
            (None, "from_esri", None),
        ],
        ids=[
            "to_esri-int",
            "to_esri-numeric-str",
            "to_esri-padded-numeric-str",
            "to_esri-wkt",
            "from_esri-city",
            "from_esri-bretsa-latest-wins",
            "from_esri-wkid-only",
            "from_esri-transportation-wkt-only",
            "from_esri-wkt2-only",
            "from_esri-empty",
            "from_esri-none",
        ],
    )
    def test_returns_converted_sr_when_input_is_valid(self, sr, direction, expected):
        result = convert_sr(sr, direction=direction)

        assert result == expected

    @pytest.mark.parametrize(
        "sr",
        [True, "", "   ", 2876.0, None],
        ids=["bool", "empty-str", "whitespace-str", "float", "none"],
    )
    def test_raises_when_to_esri_input_is_not_wkid_or_wkt(self, sr):
        with pytest.raises(
            InvalidParameterError, match=r"must be a WKID \(int\) or a WKT string"
        ):
            convert_sr(sr, direction="to_esri")

    def test_raises_key_error_when_direction_is_unknown(self):
        with pytest.raises(KeyError, match="bogus"):
            convert_sr(2876, direction="bogus")  # type: ignore


class TestCrsToSr:
    @pytest.mark.parametrize(
        "crs, expected",
        [("EPSG:2876", 2876), ("ESRI:102653", 2231)],
        ids=["epsg", "esri-code-with-epsg-equivalent"],
    )
    def test_returns_epsg_code_when_crs_has_one(self, crs, expected):
        result = crs_to_sr(CRS(crs))

        assert result == expected

    def test_returns_esri_wkt_when_crs_has_no_epsg_code(self):
        crs = CRS("+proj=aea +lat_1=29 +lat_2=45 +lon_0=-100 +datum=WGS84")

        result = crs_to_sr(crs)

        assert isinstance(result, str)
        assert result.startswith("PROJCS[")
        assert 'DATUM["D_WGS_1984"' in result


class TestSpatialReferenceEmbedding:
    @pytest.mark.parametrize(
        ("geom", "sr", "expected"),
        [
            (Point(1.0, 2.0), 2876, {"wkid": 2876}),
            (Point(1.0, 2.0), "2876", {"wkid": 2876}),
            (
                LineString([(0.0, 0.0), (1.0, 1.0)]),
                TRANSPORTATION_WKT,
                {"wkt": TRANSPORTATION_WKT},
            ),
        ],
        ids=[
            "point-wkid",
            "point-numeric-str",
            "line-wkt",
        ],
    )
    def test_embeds_spatial_reference_when_sr_is_given(self, geom, sr, expected):
        result = geometry_to_esri(geom, sr=sr)

        assert result is not None
        assert result["spatialReference"] == expected

    def test_omits_spatial_reference_when_sr_is_none(self):
        result = geometry_to_esri(Point(1.0, 2.0))

        assert result is not None
        assert "spatialReference" not in result

    def test_returns_none_when_geometry_is_null_and_sr_is_given(self):
        result = geometry_to_esri(None, sr=2876)

        assert result is None

    def test_raises_when_sr_is_invalid(self):
        with pytest.raises(InvalidParameterError, match="must be a WKID"):
            geometry_to_esri(Point(1.0, 2.0), sr="")


class TestEnvelopeToEsri:
    @pytest.mark.parametrize(
        ("sr", "expected_sr"),
        [(2876, {"wkid": 2876}), (TRANSPORTATION_WKT, {"wkt": TRANSPORTATION_WKT})],
        ids=["wkid", "wkt"],
    )
    def test_returns_bounding_box_when_given_geometry(self, sr, expected_sr):
        geom = shapely.Polygon([(0, 0), (4, 1), (2, 3)])

        result = envelope_to_esri(geom, sr)

        assert result == {
            "xmin": 0,
            "ymin": 0,
            "xmax": 4,
            "ymax": 3,
            "spatialReference": expected_sr,
        }


class TestGeometryFromEsri:
    @pytest.mark.parametrize(
        ("geom", "expected_wkt"),
        [
            ({"x": 1.5, "y": 2.5}, "POINT (1.5 2.5)"),
            ({"x": 1.5, "y": 2.5, "z": 3.5}, "POINT Z (1.5 2.5 3.5)"),
            ({"x": 1.5, "y": 2.5, "z": None}, "POINT (1.5 2.5)"),
            ({"x": 1.5, "y": 2.5, "z": "NaN"}, "POINT (1.5 2.5)"),
            ({"x": "1.5", "y": "2.5"}, "POINT (1.5 2.5)"),
        ],
        ids=["2d", "3d", "null-z", "nan-z", "numeric-strings"],
    )
    def test_returns_point_when_location_is_present(self, geom, expected_wkt):
        result = geometry_from_esri(geom)

        assert result is not None
        assert result.wkt == expected_wkt

    @pytest.mark.parametrize(
        "geom",
        [
            None,
            {},
            {"x": "NaN", "y": "NaN"},
            {"x": math.nan, "y": math.nan},
            {"xmin": "NaN", "ymin": "NaN", "xmax": "NaN", "ymax": "NaN"},
            {"rings": []},
        ],
        ids=[
            "absent",
            "empty",
            "classic-nan-strings",
            "float-nan",
            "nan-envelope",
            "no-rings",
        ],
    )
    def test_returns_none_when_geometry_is_missing(self, geom):
        assert geometry_from_esri(geom) is None

    @pytest.mark.parametrize(
        "wkt",
        [
            "MULTIPOINT ((1 2), (3 4))",
            "LINESTRING (0 0, 1 1)",
            "MULTILINESTRING ((0 0, 1 1), (2 2, 3 3))",
            "POLYGON ((0 0, 9 0, 9 9, 0 9, 0 0))",
            "POLYGON ((0 0, 9 0, 9 9, 0 9, 0 0), (2 2, 5 2, 5 5, 2 5, 2 2))",
            "MULTIPOLYGON (((0 0, 1 0, 1 1, 0 0)), ((3 3, 4 3, 4 4, 3 3)))",
            "MULTIPOLYGON (((0 0, 9 0, 9 9, 0 9, 0 0), (2 2, 7 2, 7 7, 2 7, 2 2)), "
            "((4 4, 5 4, 5 5, 4 5, 4 4)))",
        ],
        ids=[
            "multipoint",
            "line",
            "multiline",
            "polygon",
            "polygon-with-hole",
            "multipolygon",
            "island-in-hole",
        ],
    )
    def test_reads_back_shape_when_written_by_geometry_to_esri(self, wkt):
        geom = shapely.from_wkt(wkt)

        result = geometry_from_esri(geometry_to_esri(geom))

        assert result is not None
        assert result.geom_type == geom.geom_type
        assert result.equals(geom)

    def test_reads_hole_when_rings_are_reversed(self):
        shell = [[0, 0], [9, 0], [9, 9], [0, 9], [0, 0]]
        hole = [[2, 2], [5, 2], [5, 5], [2, 5], [2, 2]]

        result = geometry_from_esri({"rings": [shell[::-1], hole[::-1]]})

        assert result is not None
        assert result.equals(shapely.Polygon(shell, [hole]))

    def test_keeps_whole_polygon_when_ring_touches_itself(self):
        # One ring that runs along its outer edge, then around a hole at (2, 4).
        ring = [[0, 0], [4, 0], [4, 4], [2, 4], [3, 2], [1, 2], [2, 4], [0, 4], [0, 0]]

        result = geometry_from_esri({"rings": [ring]})

        assert result is not None
        assert result.is_valid
        assert result.area == 14
        assert result.bounds == (0, 0, 4, 4)

    @pytest.mark.parametrize(
        ("geom", "expected_wkt"),
        [
            (
                {"hasZ": True, "paths": [[[0, 0, 5], [1, 1, 6]]]},
                "LINESTRING Z (0 0 5, 1 1 6)",
            ),
            (
                {"hasM": True, "paths": [[[0, 0, 7], [1, 1, 8]]]},
                "LINESTRING (0 0, 1 1)",
            ),
            (
                {"hasZ": True, "hasM": True, "paths": [[[0, 0, 5, 7], [1, 1, 6, 8]]]},
                "LINESTRING Z (0 0 5, 1 1 6)",
            ),
        ],
        ids=["z", "m", "z-and-m"],
    )
    def test_keeps_z_and_drops_m_when_given(self, geom, expected_wkt):
        result = geometry_from_esri(geom)

        assert result is not None
        assert result.wkt == expected_wkt

    def test_returns_box_when_given_envelope(self):
        result = geometry_from_esri({"xmin": 0, "ymin": 1, "xmax": 2, "ymax": 3})

        assert result is not None
        assert result.equals(shapely.box(0, 1, 2, 3))

    @pytest.mark.parametrize(
        ("geom", "match"),
        [
            ({"curveRings": [[[0, 0]]]}, "Expected an ESRI JSON geometry"),
            ({"paths": [[[0, 0], [None, 1]]]}, "non-numeric coordinates"),
            ({"x": "abc", "y": 1}, "non-numeric coordinates"),
            ({"x": None, "y": 1}, "non-numeric coordinates"),
        ],
        ids=["curve", "null-in-path", "text-x", "null-x"],
    )
    def test_raises_service_error_when_geometry_is_unreadable(self, geom, match):
        with pytest.raises(ServiceError, match=match) as exc_info:
            geometry_from_esri(geom)

        assert exc_info.value.code == -1
        assert exc_info.value.raw_response == geom


class TestEsriGeometryType:
    @pytest.mark.parametrize(
        ("geom", "expected"),
        [
            (Point(0, 0), "esriGeometryPoint"),
            (MultiPoint([(0, 0), (1, 1)]), "esriGeometryMultipoint"),
            (LineString([(0, 0), (1, 1)]), "esriGeometryPolyline"),
            (
                MultiLineString([[(0, 0), (1, 1)], [(2, 2), (3, 3)]]),
                "esriGeometryPolyline",
            ),
            (Polygon([(0, 0), (1, 0), (1, 1)]), "esriGeometryPolygon"),
            (MultiPolygon([Polygon([(0, 0), (1, 0), (1, 1)])]), "esriGeometryPolygon"),
        ],
        ids=[
            "point",
            "multipoint",
            "linestring",
            "multilinestring",
            "polygon",
            "multipolygon",
        ],
    )
    def test_returns_esri_type_when_geometry_is_supported(self, geom, expected):
        assert esri_geometry_type(geom) == expected

    def test_raises_when_geometry_type_is_unsupported(self):
        with pytest.raises(InvalidParameterError, match="'GeometryCollection'"):
            esri_geometry_type(GeometryCollection([Point(0, 0)]))

    @pytest.mark.parametrize(
        ("geom", "expected"),
        [
            ({"x": 1, "y": 2.5}, "esriGeometryPoint"),
            ({"points": [[1, 2]]}, "esriGeometryMultipoint"),
            ({"paths": [[[0, 0], [1, 1]]]}, "esriGeometryPolyline"),
            ({"rings": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}, "esriGeometryPolygon"),
            ({"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1}, "esriGeometryEnvelope"),
            (
                {"x": 1, "y": 2, "spatialReference": {"wkid": 2876}},
                "esriGeometryPoint",
            ),
        ],
        ids=[
            "point",
            "multipoint",
            "polyline",
            "polygon",
            "envelope",
            "extra_keys_ignored",
        ],
    )
    def test_returns_esri_type_when_dict_matches_one_shape(self, geom, expected):
        assert esri_geometry_type(geom) == expected

    @pytest.mark.parametrize(
        ("geom", "match"),
        [
            ({}, "exactly one of"),
            ({"x": 1}, "exactly one of"),
            ({"x": 1, "y": 2, "points": [[1, 2]]}, "exactly one of"),
            ({"x": "1", "y": 2}, "non-numeric"),
            ({"x": True, "y": 2}, "non-numeric"),
            ({"xmin": 0, "ymin": None, "xmax": 1, "ymax": 1}, "non-numeric"),
            ({"points": []}, "empty"),
            ({"paths": []}, "empty"),
            ({"rings": []}, "empty"),
        ],
        ids=[
            "no_keys",
            "partial_point",
            "ambiguous_shape",
            "string_coordinate",
            "bool_coordinate",
            "null_envelope_coordinate",
            "empty_points",
            "empty_paths",
            "empty_rings",
        ],
    )
    def test_raises_when_dict_is_not_a_valid_esri_geometry(self, geom, match):
        with pytest.raises(InvalidParameterError, match=match):
            esri_geometry_type(geom)


class TestSrParam:
    @pytest.mark.parametrize(
        ("sr", "expected"),
        [
            (2876, "2876"),
            ("2876", "2876"),
            (" 2876 ", "2876"),
            (TRANSPORTATION_WKT, json.dumps({"wkt": TRANSPORTATION_WKT})),
        ],
        ids=["int", "numeric-str", "padded-numeric-str", "wkt"],
    )
    def test_returns_wire_form_when_sr_is_valid(self, sr, expected):
        assert sr_param(sr) == expected

    @pytest.mark.parametrize(
        "sr",
        [True, "", 2876.0, None],
        ids=["bool", "empty-str", "float", "none"],
    )
    def test_raises_when_sr_is_not_wkid_or_wkt(self, sr):
        with pytest.raises(InvalidParameterError, match="must be a WKID"):
            sr_param(sr)


class TestParseGeometry:
    @pytest.mark.parametrize(
        "geometry,expected",
        [
            ('{"x": 1, "y": 2}', {"x": 1, "y": 2}),
            ("[1, 2]", [1, 2]),
            ("1,2", {"x": 1.0, "y": 2.0}),
            (" -105.3 , 40.0 ", {"x": -105.3, "y": 40.0}),
            ("0,0,1,1", {"xmin": 0.0, "ymin": 0.0, "xmax": 1.0, "ymax": 1.0}),
            ("1,2,3", "1,2,3"),
            ("a,b", "a,b"),
            ("", ""),
        ],
        ids=[
            "esri_json_parsed",
            "non_object_json_parsed",
            "simple_point",
            "simple_point_with_whitespace",
            "simple_envelope",
            "three_numbers_unchanged",
            "non_numeric_unchanged",
            "empty_unchanged",
        ],
    )
    def test_parses_str_geometry_when_possible(self, geometry, expected):
        result = parse_geometry(geometry)

        assert result == expected

    @pytest.mark.parametrize(
        "geometry",
        [None, Point(1, 2), {"x": 1, "y": 2}],
        ids=["none", "shapely", "dict"],
    )
    def test_returns_geometry_unchanged_when_not_str(self, geometry):
        result = parse_geometry(geometry)

        assert result is geometry


class TestReadGeometry:
    @pytest.mark.parametrize(
        "value, expected",
        [
            (Point(1, 2), (Point(1, 2), None)),
            ("1,2", (Point(1, 2), None)),
            (
                {
                    "x": 1,
                    "y": 2,
                    "spatialReference": {"wkid": 102653, "latestWkid": 2231},
                },
                (Point(1, 2), 2231),
            ),
        ],
        ids=["shapely", "xy-str", "dict-with-sr"],
    )
    def test_returns_geometry_and_its_sr_when_readable(self, value, expected):
        result = read_geometry("location", value)

        assert result == expected

    @pytest.mark.parametrize(
        "value", [Point(), {"x": "NaN", "y": "NaN"}], ids=["shapely", "esri-nan"]
    )
    def test_returns_none_when_geometry_is_empty(self, value):
        result = read_geometry("location", value)

        assert result == (None, None)
