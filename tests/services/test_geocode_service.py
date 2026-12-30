import pytest
from shapely.geometry import Point, box

from archibald.exceptions import (
    InvalidParameterError,
    InvalidServiceURL,
    ServiceCapabilityError,
)
from archibald.models.capabilities import GeocodeCapabilities
from archibald.operations.geocode import (
    CandidatesOperation,
    CandidatesParams,
    GeocodeOperation,
    ReverseGeocodeOperation,
    SuggestOperation,
    SuggestParams,
)
from archibald.services.geocode_service import GeocodeService
from tests.helpers import (
    GEOCODE_SERVICE_PATH,
    WORLD_LOCATOR_PROPERTIES,
    make_geocode_metadata,
    make_response,
)


class TestGeocodeServicePath:
    def test_accepts_path_when_it_ends_in_geocode_server(self, mock_client):
        service = GeocodeService(client=mock_client, service_path=GEOCODE_SERVICE_PATH)

        assert service._service_path == GEOCODE_SERVICE_PATH

    def test_raises_when_path_is_not_a_geocode_server(self, mock_client):
        with pytest.raises(InvalidServiceURL, match="GeocodeServer"):
            GeocodeService(
                client=mock_client, service_path="services/MyService/MapServer"
            )

    def test_kind_is_geocode_server_when_constructed(self, geocode_service):
        assert geocode_service.kind == "GeocodeServer"

    def test_has_no_layers_when_constructed(self, geocode_service):
        assert not hasattr(geocode_service, "layers")


class TestGeocodeServiceAddressFields:
    @pytest.mark.parametrize(
        "address_fields, expected",
        [
            (("Address", "City", "Postal"), ["Address", "City", "Postal"]),
            (("Street", "City", "ZIP"), ["Street", "City", "ZIP"]),
            (None, []),
        ],
        ids=["modern", "classic", "key-absent"],
    )
    @pytest.mark.anyio
    async def test_returns_names_in_order_when_metadata_given(
        self, geocode_service, mock_client, address_fields, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(address_fields=address_fields)
        )

        result = await geocode_service.address_fields()

        assert result.names == expected


class TestGeocodeServiceCandidateFields:
    @pytest.mark.parametrize(
        "candidate_fields, expected",
        [
            (("Match_addr", "Addr_type"), ["Match_addr", "Addr_type"]),
            (None, []),
        ],
        ids=["listed", "key-absent"],
    )
    @pytest.mark.anyio
    async def test_returns_names_in_order_when_metadata_given(
        self, geocode_service, mock_client, candidate_fields, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(candidate_fields=candidate_fields)
        )

        result = await geocode_service.candidate_fields()

        assert result.names == expected


class TestGeocodeServiceCategories:
    @pytest.mark.parametrize(
        "categories, expected",
        [
            (
                [
                    {
                        "name": "Address",
                        "categories": [
                            {
                                "name": "Street Address",
                                "categories": [{"name": "Intersection"}],
                            },
                            {"name": "Street Name"},
                        ],
                    },
                    {"name": "Postal"},
                ],
                ("Address", "Street Address", "Intersection", "Street Name", "Postal"),
            ),
            (None, ()),
        ],
        ids=["nested", "key-absent"],
    )
    @pytest.mark.anyio
    async def test_returns_every_name_parents_first_when_metadata_given(
        self, geocode_service, mock_client, categories, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(categories=categories)
        )

        result = await geocode_service.categories()

        assert result == expected


class TestGeocodeServiceBatchSizes:
    @pytest.mark.parametrize(
        "method, locator_properties, expected",
        [
            ("max_batch_size", {"MaxBatchSize": 500, "SuggestedBatchSize": 150}, 500),
            ("max_batch_size", {"MaxBatchSize": "1000"}, 1000),
            ("max_batch_size", {"SuggestedBatchSize": 150}, None),
            (
                "suggested_batch_size",
                {"MaxBatchSize": 500, "SuggestedBatchSize": 150},
                150,
            ),
            ("suggested_batch_size", {"SuggestedBatchSize": "150"}, 150),
            ("suggested_batch_size", {"MaxBatchSize": 500}, None),
        ],
        ids=[
            "max-int",
            "max-string",
            "max-absent",
            "suggested-int",
            "suggested-string",
            "suggested-absent",
        ],
    )
    @pytest.mark.anyio
    async def test_returns_expected_size_when_metadata_given(
        self, geocode_service, mock_client, method, locator_properties, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=locator_properties)
        )

        result = await getattr(geocode_service, method)()

        assert result == expected


class TestGeocodeServiceIsWorldLocator:
    @pytest.mark.parametrize(
        "locator_properties, expected",
        [
            ({"isAGOWorldLocator": True}, True),
            ({"isAGOWorldLocator": False}, False),
            ({"MaxBatchSize": 1000}, False),
        ],
        ids=["world", "not-world", "absent"],
    )
    @pytest.mark.anyio
    async def test_returns_flag_when_metadata_given(
        self, geocode_service, mock_client, locator_properties, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=locator_properties)
        )

        result = await geocode_service.is_world_locator()

        assert result is expected


class TestGeocodeServiceCreditsWarning:
    @pytest.mark.parametrize(
        "method, argument, options",
        [
            ("geocode", ["1777 Broadway"], {}),
            ("find_candidates", "1777 Broadway", {}),
            ("reverse_geocode", Point(-105.28, 40.02), {"in_sr": 4326}),
        ],
        ids=["geocode", "find-candidates", "reverse-geocode"],
    )
    @pytest.mark.anyio
    async def test_names_the_callers_file_when_warning(
        self, geocode_service, mock_client, method, argument, options
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=WORLD_LOCATOR_PROPERTIES)
        )
        mock_client.post.return_value = make_response({"candidates": []})

        with pytest.warns(UserWarning, match="credits") as record:
            await getattr(geocode_service, method)(argument, **options)

        assert record[0].filename == __file__


class TestGeocodeServiceCapabilities:
    @pytest.mark.anyio
    async def test_returns_capabilities_when_metadata_given(
        self, geocode_service, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(capabilities="Geocode,ReverseGeocode")
        )

        result = await geocode_service.geocode_capabilities()

        assert result == GeocodeCapabilities(
            batch_geocode=True, geocode=True, reverse_geocode=True, suggest=False
        )


class TestGeocodeServiceFindCandidates:
    @pytest.mark.anyio
    async def test_passes_every_argument_to_operation_when_geocode_advertised(
        self, geocode_service, mock_client, mocker
    ):
        mock_client.get.return_value = make_response(make_geocode_metadata())
        geocode_service._candidates_op = mocker.create_autospec(
            CandidatesOperation, instance=True
        )
        arguments = {
            "magic_key": "dHA9MCN0dj1h",
            "max_locations": 3,
            "min_score": 90,
            "out_fields": ["Addr_type", "City"],
            "out_sr": 4326,
            "location": Point(-105.28, 40.02),
            "search_extent": box(-105.3, 39.9, -105.2, 40.1),
            "in_sr": 4326,
            "category": ["Address"],
            "country_code": "USA",
            "location_type": "rooftop",
            "preferred_label_values": ["postal_city", "primary_street"],
            "match_out_of_range": False,
            "lang_code": "en",
            "for_storage": True,
            "screen": ("empty", "po_box"),
        }

        result = await geocode_service.find_candidates("1777 Broadway", **arguments)

        geocode_service._candidates_op.execute.assert_awaited_once_with(
            CandidatesParams(address="1777 Broadway", **arguments)
        )
        assert result is geocode_service._candidates_op.execute.return_value

    @pytest.mark.anyio
    async def test_raises_service_capability_error_without_posting_when_not_advertised(
        self, geocode_service, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(capabilities="ReverseGeocode,Suggest")
        )

        with pytest.raises(ServiceCapabilityError, match="does not support geocoding"):
            await geocode_service.find_candidates("1777 Broadway")

        mock_client.post.assert_not_awaited()

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_any_request_when_option_invalid(
        self, geocode_service, mock_client
    ):
        with pytest.raises(InvalidParameterError, match="max_locations must be an int"):
            await geocode_service.find_candidates("1777 Broadway", max_locations=0)

        mock_client.get.assert_not_awaited()
        mock_client.post.assert_not_awaited()


class TestGeocodeServiceGeocode:
    @pytest.mark.anyio
    async def test_passes_every_argument_to_operation_when_batches_supported(
        self, geocode_service, mock_client, mocker
    ):
        mock_client.get.return_value = make_response(make_geocode_metadata())
        geocode_service._geocode_op = mocker.create_autospec(
            GeocodeOperation, instance=True
        )
        # address_column and field_map can't be used together, so real params would raise
        params_class = mocker.patch(
            "archibald.services.geocode_service.GeocodeParams", autospec=True
        )
        arguments = {
            "address_column": "site_address",
            "field_map": {"zip": "Postal"},
            "batch_size": 50,
            "dedupe": False,
            "min_score": 90,
            "out_fields": ["Addr_type", "City"],
            "out_sr": 4326,
            "search_extent": box(-105.3, 39.9, -105.2, 40.1),
            "in_sr": 4326,
            "category": ["Address"],
            "country_code": "USA",
            "location_type": "rooftop",
            "preferred_label_values": ["postal_city", "primary_street"],
            "match_out_of_range": False,
            "lang_code": "en",
            "screen": ("empty", "po_box"),
        }

        result = await geocode_service.geocode(["1777 Broadway"], **arguments)

        params_class.assert_called_once_with(addresses=["1777 Broadway"], **arguments)
        geocode_service._geocode_op.execute.assert_awaited_once_with(
            params_class.return_value
        )
        assert result is geocode_service._geocode_op.execute.return_value

    @pytest.mark.parametrize(
        "metadata",
        [
            {"capabilities": "ReverseGeocode,Suggest"},
            {"locator_properties": {}},
        ],
        ids=["geocode-not-advertised", "no-max-batch-size"],
    )
    @pytest.mark.anyio
    async def test_raises_service_capability_error_without_posting_when_batches_unsupported(
        self, geocode_service, mock_client, metadata
    ):
        mock_client.get.return_value = make_response(make_geocode_metadata(**metadata))

        with pytest.raises(
            ServiceCapabilityError, match="does not support batch geocoding"
        ):
            await geocode_service.geocode(["1777 Broadway"])

        mock_client.post.assert_not_awaited()

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_any_request_when_option_invalid(
        self, geocode_service, mock_client
    ):
        with pytest.raises(InvalidParameterError, match="batch_size must be an int"):
            await geocode_service.geocode(["1777 Broadway"], batch_size=0)

        mock_client.get.assert_not_awaited()
        mock_client.post.assert_not_awaited()


class TestGeocodeServiceReverseGeocode:
    @pytest.mark.anyio
    async def test_passes_every_argument_to_operation_when_reverse_geocode_advertised(
        self, geocode_service, mock_client, mocker
    ):
        mock_client.get.return_value = make_response(make_geocode_metadata())
        geocode_service._reverse_geocode_op = mocker.create_autospec(
            ReverseGeocodeOperation, instance=True
        )
        # real params hold a DataFrame, so they can't be compared with ==
        params_class = mocker.patch(
            "archibald.services.geocode_service.ReverseGeocodeParams", autospec=True
        )
        points = [Point(-105.28, 40.02)]
        arguments = {
            "in_sr": 4326,
            "dedupe": False,
            "feature_types": ["point_address", "street_intersection"],
            "out_fields": ["Addr_type", "City"],
            "out_sr": 2876,
            "location_type": "rooftop",
            "preferred_label_values": ["postal_city", "primary_street"],
            "lang_code": "en",
            "for_storage": True,
        }

        result = await geocode_service.reverse_geocode(points, **arguments)

        params_class.assert_called_once_with(points=points, **arguments)
        geocode_service._reverse_geocode_op.execute.assert_awaited_once_with(
            params_class.return_value
        )
        assert result is geocode_service._reverse_geocode_op.execute.return_value

    @pytest.mark.anyio
    async def test_raises_service_capability_error_without_posting_when_not_advertised(
        self, geocode_service, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(capabilities="Geocode,Suggest")
        )

        with pytest.raises(
            ServiceCapabilityError, match="does not support reverse geocoding"
        ):
            await geocode_service.reverse_geocode(Point(-105.28, 40.02), in_sr=4326)

        mock_client.post.assert_not_awaited()

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_any_request_when_in_sr_missing(
        self, geocode_service, mock_client
    ):
        with pytest.raises(InvalidParameterError, match="pass in_sr"):
            await geocode_service.reverse_geocode(Point(-105.28, 40.02))

        mock_client.get.assert_not_awaited()
        mock_client.post.assert_not_awaited()


class TestGeocodeServiceSuggest:
    @pytest.mark.anyio
    async def test_passes_every_argument_to_operation_when_suggest_advertised(
        self, geocode_service, mock_client, mocker
    ):
        mock_client.get.return_value = make_response(make_geocode_metadata())
        geocode_service._suggest_op = mocker.create_autospec(
            SuggestOperation, instance=True
        )
        arguments = {
            "max_suggestions": 3,
            "location": Point(-105.28, 40.02),
            "search_extent": box(-105.3, 39.9, -105.2, 40.1),
            "in_sr": 4326,
            "category": ["Address"],
            "country_code": "USA",
            "preferred_label_value": "postal_city",
        }

        result = await geocode_service.suggest("Broadway", **arguments)

        geocode_service._suggest_op.execute.assert_awaited_once_with(
            SuggestParams(text="Broadway", **arguments)
        )
        assert result is geocode_service._suggest_op.execute.return_value

    @pytest.mark.anyio
    async def test_raises_service_capability_error_without_posting_when_not_advertised(
        self, geocode_service, mock_client
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(capabilities="Geocode,ReverseGeocode")
        )

        with pytest.raises(ServiceCapabilityError, match="does not support suggest"):
            await geocode_service.suggest("Broadway")

        mock_client.post.assert_not_awaited()

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_any_request_when_text_blank(
        self, geocode_service, mock_client
    ):
        with pytest.raises(InvalidParameterError, match="text must be a str"):
            await geocode_service.suggest(" ")

        mock_client.get.assert_not_awaited()
        mock_client.post.assert_not_awaited()


class TestGeocodeServiceIntersectionConnectors:
    @pytest.mark.parametrize(
        "locator_properties, expected",
        [
            ({"IntersectionConnectors": "& @ | and"}, ("&", "@", "|", "and")),
            ({}, ("&", "@", "|", "and", "at")),
        ],
        ids=["listed", "key-absent"],
    )
    @pytest.mark.anyio
    async def test_returns_listed_or_default_connectors_when_metadata_given(
        self, geocode_service, mock_client, locator_properties, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=locator_properties)
        )

        result = await geocode_service._intersection_connectors()

        assert result == expected


class TestGeocodeServiceLocatorProperties:
    @pytest.mark.parametrize(
        "locator_properties, expected",
        [({"MaxBatchSize": 500}, {"MaxBatchSize": 500}), (None, {})],
        ids=["listed", "key-absent"],
    )
    @pytest.mark.anyio
    async def test_returns_properties_or_empty_dict_when_metadata_given(
        self, geocode_service, mock_client, locator_properties, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(locator_properties=locator_properties)
        )

        result = await geocode_service._locator_properties()

        assert result == expected


class TestGeocodeServiceSingleLineField:
    @pytest.mark.parametrize(
        "single_line_field, expected",
        [
            ("SingleLine", "SingleLine"),
            ("Single Line Input", "Single Line Input"),
            (None, None),
        ],
        ids=["modern", "classic", "key-absent"],
    )
    @pytest.mark.anyio
    async def test_returns_name_or_none_when_metadata_given(
        self, geocode_service, mock_client, single_line_field, expected
    ):
        mock_client.get.return_value = make_response(
            make_geocode_metadata(single_line_field=single_line_field)
        )

        result = await geocode_service._single_line_field()

        assert result == expected
