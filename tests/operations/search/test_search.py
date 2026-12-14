"""Tests for SearchOperation."""

import anyio
import pytest

from archibald.exceptions import (
    ConfigurationError,
    InvalidParameterError,
    ServiceError,
    TruncatedResponseError,
)
from archibald.operations.search import SearchQueryFilter
from tests.helpers import get_search_windows, make_search_portal

SEARCH_URL = "https://www.arcgis.com/sharing/rest/search"


class TestOrganizationLimit:
    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_search_portal(1)], ids=["one_hit"])
    @pytest.mark.parametrize(
        "text,expected",
        [("trails", '(("trails")) AND orgid:abc123'), (None, "orgid:abc123")],
        ids=["with_text", "empty_filter"],
    )
    async def test_limits_search_to_portal_org_when_inside_org(
        self, search_operation, sent_requests, text, expected
    ):
        await search_operation.execute(SearchQueryFilter(text=text), limit=10)

        assert sent_requests[-1].url.copy_with(query=None) == SEARCH_URL
        assert sent_requests[-1].url.params["q"] == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_search_portal(1)], ids=["one_hit"])
    async def test_sends_only_the_search_when_outside_org(
        self, search_operation, sent_requests
    ):
        query_filter = SearchQueryFilter(text="trails", outside_org=True)

        await search_operation.execute(query_filter, limit=10)

        assert [request.url.params["q"] for request in sent_requests] == [
            '(("trails"))'
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [make_search_portal(1, org_id=None)], ids=["no_org"]
    )
    async def test_raises_configuration_error_without_searching_when_portal_has_no_org(
        self, search_operation, sent_requests
    ):
        with pytest.raises(
            ConfigurationError, match="https://www.arcgis.com reports no organization"
        ):
            await search_operation.execute(SearchQueryFilter(text="trails"), limit=10)

        assert get_search_windows(sent_requests) == []


class TestLimit:
    @pytest.mark.anyio
    @pytest.mark.parametrize("limit", [0, 10_001], ids=["zero", "over_maximum"])
    async def test_raises_invalid_parameter_error_without_request_when_out_of_range(
        self, search_operation, sent_requests, limit
    ):
        with pytest.raises(InvalidParameterError, match=f"Invalid limit {limit}:"):
            await search_operation.execute(
                SearchQueryFilter(text="trails"), limit=limit
            )

        assert sent_requests == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [make_search_portal(10_000)], ids=["10000_hits"]
    )
    async def test_raises_truncated_response_error_after_one_page_when_unlimited(
        self, search_operation, sent_requests
    ):
        with pytest.raises(
            TruncatedResponseError, match="matches 10,000 or more items"
        ):
            await search_operation.execute(SearchQueryFilter(text="trails"), limit=None)

        assert get_search_windows(sent_requests) == [(1, 100)]


class TestPaging:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,limit,expected_windows,expected_count",
        [
            (make_search_portal(0), 100, [(1, 100)], 0),
            (make_search_portal(42), None, [(1, 100)], 42),
            (make_search_portal(100), None, [(1, 100)], 100),
            (make_search_portal(42), 10_000, [(1, 100)], 42),
            (make_search_portal(250), 10, [(1, 10)], 10),
            (make_search_portal(10_000), 10, [(1, 10)], 10),
            (make_search_portal(250), 150, [(1, 100), (101, 50)], 150),
            (make_search_portal(250), 200, [(1, 100), (101, 100)], 200),
            (
                make_search_portal(250),
                1000,
                [(1, 100), (101, 100), (201, 50)],
                250,
            ),
            (
                make_search_portal(250),
                None,
                [(1, 100), (101, 100), (201, 50)],
                250,
            ),
        ],
        ids=[
            "no_hits",
            "partial_page",
            "exactly_one_page",
            "maximum_limit",
            "limit_under_a_page",
            "limited_with_10000_hits",
            "limit_mid_page",
            "limit_at_page_end",
            "limit_over_total",
            "unlimited",
        ],
    )
    async def test_requests_only_the_pages_needed_when_limit_and_total_vary(
        self, search_operation, sent_requests, limit, expected_windows, expected_count
    ):
        result = await search_operation.execute(
            SearchQueryFilter(text="trails"), limit=limit
        )

        assert get_search_windows(sent_requests) == expected_windows
        assert [item.title for item in result.items] == [
            f"Item {n}" for n in range(1, expected_count + 1)
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize("response_body", [make_search_portal(250)], ids=["250"])
    async def test_reports_every_match_in_total_when_limited(self, search_operation):
        result = await search_operation.execute(
            SearchQueryFilter(text="trails"), limit=10
        )

        assert result.total == 250

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [make_search_portal(300, delays={101: 0.05})],
        ids=["second_page_last"],
    )
    async def test_keeps_portal_order_when_pages_arrive_out_of_order(
        self, search_operation
    ):
        result = await search_operation.execute(
            SearchQueryFilter(text="trails"), limit=None
        )

        assert [item.title for item in result.items] == [
            f"Item {n}" for n in range(1, 301)
        ]


class TestPageFailure:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body", [make_search_portal(250, failing_start=201)], ids=["page_3"]
    )
    async def test_raises_the_pages_own_error_with_a_note_when_a_page_fails(
        self, search_operation
    ):
        with pytest.raises(ServiceError, match="Search failed") as exc_info:
            await search_operation.execute(SearchQueryFilter(text="trails"), limit=None)

        assert exc_info.value.__notes__ == [
            f"While fetching search hits 201-250 of 250 from {SEARCH_URL}"
        ]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [make_search_portal(250, failing_start=201, delays={101: 60})],
        ids=["page_2_hangs"],
    )
    async def test_cancels_the_other_pages_when_a_page_fails(self, search_operation):
        with anyio.fail_after(5):
            with pytest.raises(ServiceError, match="Search failed"):
                await search_operation.execute(
                    SearchQueryFilter(text="trails"), limit=None
                )
