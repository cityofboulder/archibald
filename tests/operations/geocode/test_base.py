"""Tests for BaseGeocodeOperation."""

import pytest

from archibald.exceptions import InvalidParameterError
from archibald.operations.geocode import CandidatesParams
from tests.helpers import GEOCODE_SERVICE_PATH, make_geocode_metadata, make_response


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


class TestResolveAddress:
    @pytest.mark.parametrize(
        "address, expected",
        [
            ("1777 Broadway", {"SingleLine": "1777 Broadway"}),
            (
                {"POSTAL": "80302", "address": "1777 Broadway"},
                {"Postal": "80302", "Address": "1777 Broadway"},
            ),
            ("", {"SingleLine": ""}),
            ({}, {}),
        ],
        ids=["one-line", "fields-case-differs", "blank-line", "no-fields"],
    )
    @pytest.mark.anyio
    async def test_returns_values_by_locator_field_when_fields_listed(
        self, base_geocode_operation, address, expected
    ):
        result = await base_geocode_operation._resolve_address(address)

        assert result == expected

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_when_field_unlisted(
        self, base_geocode_operation
    ):
        with pytest.raises(InvalidParameterError, match="Unknown field names: Zip"):
            await base_geocode_operation._resolve_address({"Zip": "80302"})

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
            await base_geocode_operation._resolve_address("Broadway")


class TestScreenAddress:
    @pytest.mark.parametrize(
        "address, rules, expected",
        [
            ("", ["empty"], "empty"),
            ({}, ["empty"], "empty"),
            ({"Address": "PO Box 791", "City": "Boulder"}, ["po_box"], "po_box"),
        ],
        ids=["blank-line", "no-fields", "street-field"],
    )
    @pytest.mark.anyio
    async def test_returns_rule_and_reason_when_rule_applies(
        self, base_geocode_operation, address, rules, expected
    ):
        screened = await base_geocode_operation._screen_address(address, rules)

        assert screened is not None
        rule, reason = screened
        assert rule == expected
        assert reason

    @pytest.mark.parametrize(
        "address, rules",
        [
            ("PO Box 791", ["empty"]),
            ("", []),
            ("Broadway & Pearl St", ["alpha_only"]),
        ],
        ids=["rule-not-chosen", "no-rules", "locator-connector"],
    )
    @pytest.mark.anyio
    async def test_returns_none_when_no_rule_applies(
        self, base_geocode_operation, address, rules
    ):
        assert await base_geocode_operation._screen_address(address, rules) is None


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
