"""Tests for BaseGeocodeOperation."""

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import CandidatesParams
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    WORLD_LOCATOR_PROPERTIES,
    make_geocode_metadata,
    make_response,
)


class TestBuildMatchOptions:
    def test_returns_only_out_fields_when_no_shared_option_given(
        self, base_geocode_operation
    ):
        params = CandidatesParams(
            address="1777 Broadway",
            magic_key="key-1",
            max_locations=3,
            location="-105.28,40.02",
            in_sr=4326,
        )

        data = base_geocode_operation._build_match_options(params)

        assert data == {"outFields": "*"}


class TestPrepareAddresses:
    @pytest.mark.parametrize(
        "single_line_field",
        ["SingleLine", "Single Line Input"],
        ids=["modern", "classic"],
    )
    @pytest.mark.anyio
    async def test_uses_locator_one_line_field_when_address_is_one_line(
        self, base_geocode_operation, mock_client, single_line_field
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(single_line_field=single_line_field)
        )

        prepared = await base_geocode_operation._prepare_addresses(
            ["1777 Broadway"], ()
        )

        assert prepared == [({single_line_field: "1777 Broadway"}, None)]

    @pytest.mark.anyio
    async def test_keeps_order_and_locator_spelling_when_fields_differ_by_address(
        self, base_geocode_operation
    ):
        addresses = [
            {"address": "1777 Broadway", "POSTAL": "80302"},
            {"City": "Boulder", "Address": "1739 Broadway"},
        ]

        prepared = await base_geocode_operation._prepare_addresses(addresses, ())

        assert prepared == [
            ({"Address": "1777 Broadway", "Postal": "80302"}, None),
            ({"City": "Boulder", "Address": "1739 Broadway"}, None),
        ]

    @pytest.mark.anyio
    async def test_screens_only_the_address_a_rule_applies_to_when_given_several(
        self, base_geocode_operation
    ):
        addresses = [
            {"address": "1777 Broadway"},
            {"address": "PO Box 791", "city": "Boulder"},
            {"address": "1739 Broadway"},
        ]

        prepared = await base_geocode_operation._prepare_addresses(
            addresses, ["po_box"]
        )

        assert [screened and screened[0] for _, screened in prepared] == [
            None,
            "po_box",
            None,
        ]

    @pytest.mark.anyio
    async def test_passes_alpha_only_when_address_has_a_locator_connector(
        self, base_geocode_operation
    ):
        prepared = await base_geocode_operation._prepare_addresses(
            ["Broadway & Pearl St"], ["alpha_only"]
        )

        assert prepared == [({"SingleLine": "Broadway & Pearl St"}, None)]

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_when_field_unlisted(
        self, base_geocode_operation
    ):
        with pytest.raises(InvalidParameterError, match="Unknown field names: Zip"):
            await base_geocode_operation._prepare_addresses([{"Zip": "80302"}], ())

    @pytest.mark.anyio
    async def test_raises_listing_address_fields_when_locator_has_no_one_line_field(
        self, base_geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(single_line_field=None)
        )

        with pytest.raises(
            InvalidParameterError,
            match="doesn't take one-line addresses.*Address, City, Region, Postal",
        ):
            await base_geocode_operation._prepare_addresses(["Broadway"], ())

    @pytest.mark.anyio
    async def test_screens_blank_address_when_locator_has_no_one_line_field(
        self, base_geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(single_line_field=None)
        )

        prepared = await base_geocode_operation._prepare_addresses(
            [{"Address": "1777 Broadway"}, ""], ["empty"]
        )

        assert prepared == [
            ({"Address": "1777 Broadway"}, None),
            ({}, ("empty", "Address is blank.")),
        ]


class TestValidateCategory:
    @pytest.mark.parametrize(
        "category",
        [("Address", "Street Name"), ("street name",)],
        ids=["as-listed", "case-differs"],
    )
    @pytest.mark.anyio
    async def test_passes_when_every_category_is_listed(
        self, base_geocode_operation, mock_client, category
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(
                categories=[
                    {"name": "Address", "categories": [{"name": "Street Name"}]}
                ]
            )
        )

        await base_geocode_operation._validate_category(category)

    @pytest.mark.anyio
    async def test_raises_naming_only_the_unlisted_when_one_is_unlisted(
        self, base_geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Address"}])
        )

        with pytest.raises(
            InvalidParameterError,
            match=f"Invalid category for {GEOCODE_SERVICE_PATH}: 'POI'.",
        ):
            await base_geocode_operation._validate_category(("Address", "POI"))


class TestValidateMatchOptions:
    @pytest.mark.anyio
    async def test_passes_when_every_name_is_listed(
        self, base_geocode_operation, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=[{"name": "Address"}])
        )
        params = CandidatesParams(
            address="Broadway", category="Address", out_fields=["Addr_type", "City"]
        )

        await base_geocode_operation._validate_match_options(params)

    @pytest.mark.parametrize(
        "arguments, message",
        [
            ({"out_fields": "city"}, "Unknown field names: city"),
            ({"category": "POI"}, "Invalid category"),
        ],
        ids=["out-field-case-differs", "category"],
    )
    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_when_name_unlisted(
        self, base_geocode_operation, arguments, message
    ):
        params = CandidatesParams(address="Broadway", **arguments)

        with pytest.raises(InvalidParameterError, match=message):
            await base_geocode_operation._validate_match_options(params)


class TestWarnCredits:
    @pytest.mark.parametrize(
        "count, kind, expected",
        [
            (1, "address", "sending 1 address to"),
            (18, "address", "sending 18 addresses to"),
            (1, "point", "sending 1 point to"),
            (18, "point", "sending 18 points to"),
        ],
        ids=["one-address", "addresses", "one-point", "points"],
    )
    @pytest.mark.anyio
    async def test_warns_with_count_when_locator_is_world(
        self, base_geocode_operation, mock_client, count, kind, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=WORLD_LOCATOR_PROPERTIES)
        )

        with pytest.warns(
            UserWarning,
            match=f"^This may use ArcGIS Online credits: {expected} Esri's World",
        ):
            await base_geocode_operation._warn_credits(count, kind=kind)

    @pytest.mark.parametrize(
        "locator_properties, count",
        [({"isAGOWorldLocator": False}, 18), (WORLD_LOCATOR_PROPERTIES, 0)],
        ids=["not-world", "nothing-to-send"],
    )
    @pytest.mark.anyio
    async def test_does_not_warn_when_no_credits_can_be_used(
        self, base_geocode_operation, mock_client, recwarn, locator_properties, count
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=locator_properties)
        )

        await base_geocode_operation._warn_credits(count, kind="address")

        assert not recwarn.list
