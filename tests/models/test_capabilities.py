"""Tests for the capability models."""

import pytest

from archibald.models import (
    AttachmentCapabilities,
    EditCapabilities,
    QueryCapabilities,
)
from archibald.models.capabilities import GeocodeCapabilities
from tests.helpers import (
    CAPABILITY_FLAG_CASES,
    CAPABILITY_FLAG_IDS,
    make_flag_metadata,
    make_geocode_metadata,
)


class TestFromMetadata:
    @pytest.mark.parametrize(
        ("cls", "expected"),
        [
            (
                AttachmentCapabilities,
                AttachmentCapabilities(
                    enabled=False,
                    query=False,
                    query_count_only=False,
                    query_order_by_fields=False,
                ),
            ),
            (
                EditCapabilities,
                EditCapabilities(
                    apply_edits=False,
                    async_apply_edits=False,
                    rollback_on_failure=False,
                    update=False,
                ),
            ),
            (
                GeocodeCapabilities,
                GeocodeCapabilities(
                    batch_geocode=False,
                    geocode=False,
                    reverse_geocode=False,
                    suggest=False,
                ),
            ),
            (
                QueryCapabilities,
                QueryCapabilities(
                    distinct=False,
                    having_clause=False,
                    pagination_on_aggregated_queries=False,
                    percentile_statistics=False,
                    query=False,
                    query_with_distance=False,
                    returning_query_extent=False,
                    spatial_relationships=None,
                    statistics=False,
                ),
            ),
        ],
        ids=["attachment", "edit", "geocode", "query"],
    )
    def test_returns_nothing_supported_when_metadata_is_empty(self, cls, expected):
        result = cls.from_metadata({})

        assert result == expected

    @pytest.mark.parametrize("value", [True, False], ids=["true", "false"])
    @pytest.mark.parametrize(
        ("cls", "field", "path"), CAPABILITY_FLAG_CASES, ids=CAPABILITY_FLAG_IDS
    )
    def test_reads_flag_when_metadata_key_is_present(self, cls, field, path, value):
        metadata = make_flag_metadata(path, value)

        result = cls.from_metadata(metadata)

        assert getattr(result, field) is value


class TestCapabilitiesString:
    @pytest.mark.parametrize(
        ("cls", "field", "capabilities", "expected"),
        [
            (QueryCapabilities, "query", "Create,Delete,Query,Update,Editing", True),
            (QueryCapabilities, "query", "Create,Delete,Update,Editing", False),
            (
                EditCapabilities,
                "apply_edits",
                "Create,Delete,Query,Update,Editing",
                True,
            ),
            (EditCapabilities, "apply_edits", "Query", False),
            (EditCapabilities, "update", "Create,Delete,Query,Update,Editing", True),
            (EditCapabilities, "update", "Create,Delete,Query,Editing", False),
        ],
        ids=[
            "query-listed",
            "query-unlisted",
            "apply_edits-listed",
            "apply_edits-unlisted",
            "update-listed",
            "update-unlisted",
        ],
    )
    def test_reads_name_when_parsing_capabilities(
        self, cls, field, capabilities, expected
    ):
        metadata = {"capabilities": capabilities}

        result = cls.from_metadata(metadata)

        assert getattr(result, field) is expected


class TestSpatialRelationships:
    def test_is_none_when_key_is_absent(self):
        result = QueryCapabilities.from_metadata({})

        assert result.spatial_relationships is None

    @pytest.mark.parametrize(
        "rels",
        [["esriSpatialRelIntersects", "esriSpatialRelWithin"], []],
        ids=["advertised", "empty"],
    )
    def test_is_frozenset_when_key_is_present(self, rels):
        metadata = {"supportedSpatialRelationships": rels}

        result = QueryCapabilities.from_metadata(metadata)

        assert result.spatial_relationships == frozenset(rels)
        assert isinstance(result.spatial_relationships, frozenset)


class TestGeocodeCapabilities:
    @pytest.mark.parametrize(
        ("capabilities", "expected"),
        [
            ("Geocode,ReverseGeocode,Suggest", (True, True, True)),
            ("Geocode,ReverseGeocode", (True, True, False)),
            ("ReverseGeocode", (False, True, False)),
            ("", (False, False, False)),
        ],
        ids=["all", "no-suggest", "reverse-only", "empty"],
    )
    def test_reports_advertised_operations_when_capabilities_given(
        self, capabilities, expected
    ):
        metadata = make_geocode_metadata(capabilities=capabilities)

        result = GeocodeCapabilities.from_metadata(metadata)

        assert (result.geocode, result.reverse_geocode, result.suggest) == expected

    @pytest.mark.parametrize(
        ("capabilities", "locator_properties", "expected"),
        [
            ("Geocode,ReverseGeocode", {"MaxBatchSize": 500}, True),
            ("Geocode,ReverseGeocode", {"MaxBatchSize": "1000"}, True),
            ("Geocode,ReverseGeocode", {"MaxBatchSize": 0}, False),
            ("Geocode,ReverseGeocode", {}, False),
        ],
        ids=[
            "max-batch-size",
            "string-max-batch-size",
            "zero-max-batch-size",
            "no-max-batch-size",
        ],
    )
    def test_reports_batch_support_when_max_batch_size_given(
        self, capabilities, locator_properties, expected
    ):
        metadata = make_geocode_metadata(
            capabilities=capabilities, locator_properties=locator_properties
        )

        result = GeocodeCapabilities.from_metadata(metadata)

        assert result.batch_geocode is expected
