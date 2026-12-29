import anyio
import pytest

from archibald.errors import (
    failed_items,
    failure_error,
    fetch_all_or_raise,
    handle_esri_errors,
    is_outcome_unknown,
    parse_esri_error,
)
from archibald.exceptions import (
    AddressNotFoundError,
    AuthorizationError,
    NotFoundError,
    ServiceError,
    TokenExpiredError,
    TokenMissingError,
)
from tests.helpers import (
    NON_ENVELOPE_FAILURE_CASES,
    OUTCOME_UNKNOWN_CASES,
    STATUS_URL,
    make_arcgis_error,
    make_decorated_call,
    make_fetch,
    make_response,
)


class TestIsOutcomeUnknown:
    @pytest.mark.parametrize("exc, expected", OUTCOME_UNKNOWN_CASES)
    def test_returns_expected_when_exception_given(self, exc, expected):
        assert is_outcome_unknown(exc) is expected


class TestFailedItems:
    def test_warns_when_called(self):
        exc = make_arcgis_error(ServiceError, 400, "Rolled back.")

        with pytest.warns(DeprecationWarning, match="failed_items is deprecated"):
            failed_items(exc, [1], outcome_unknown=True)

    @pytest.mark.parametrize(
        "exc",
        [
            pytest.param(
                make_arcgis_error(ServiceError, 400, "Rolled back."), id="envelope"
            ),
            *NON_ENVELOPE_FAILURE_CASES,
        ],
    )
    def test_returns_one_failure_error_item_per_id_when_called(self, exc):
        expected = failure_error(exc, outcome_unknown=True, status_url=STATUS_URL)

        with pytest.warns(DeprecationWarning):
            items = failed_items(
                exc, [3, 1, 2], outcome_unknown=True, status_url=STATUS_URL
            )

        assert [item.object_id for item in items] == [3, 1, 2]
        assert all(item.success is False for item in items)
        assert [item.error for item in items] == [expected] * 3


class TestFailureError:
    @pytest.mark.parametrize("outcome_unknown", [True, False], ids=["unknown", "known"])
    def test_returns_server_error_when_exception_carries_envelope(
        self, outcome_unknown
    ):
        exc = make_arcgis_error(ServiceError, 400, "Unable to complete operation.")

        error = failure_error(exc, outcome_unknown=outcome_unknown)

        assert error == {"code": 400, "message": "Unable to complete operation."}

    @pytest.mark.parametrize("outcome_unknown", [True, False], ids=["unknown", "known"])
    @pytest.mark.parametrize("exc", NON_ENVELOPE_FAILURE_CASES)
    def test_returns_exception_error_when_exception_has_no_envelope(
        self, exc, outcome_unknown
    ):
        error = failure_error(exc, outcome_unknown=outcome_unknown)

        assert error["exception"] == type(exc).__name__
        assert error["outcome_unknown"] is outcome_unknown

    @pytest.mark.parametrize(
        "exc",
        [
            pytest.param(
                make_arcgis_error(ServiceError, 400, "Rolled back."), id="envelope"
            ),
            *NON_ENVELOPE_FAILURE_CASES,
        ],
    )
    def test_error_carries_status_url_when_provided(self, exc):
        error = failure_error(exc, outcome_unknown=True, status_url=STATUS_URL)

        assert error["status_url"] == STATUS_URL

    def test_leaves_envelope_unchanged_when_status_url_provided(self):
        exc = make_arcgis_error(ServiceError, 400, "Rolled back.")

        failure_error(exc, outcome_unknown=True, status_url=STATUS_URL)

        assert exc.raw_response == {"error": {"code": 400, "message": "Rolled back."}}


class TestFetchAllOrRaise:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "items,expected",
        [(["a", "b", "c"], ["A", "B", "C"]), ([], [])],
        ids=["first_item_finishes_last", "no_items"],
    )
    async def test_returns_results_in_item_order_when_every_fetch_succeeds(
        self, items, expected
    ):
        fetch = make_fetch(delays={"a": 0.05})

        result = await fetch_all_or_raise(fetch, items, describe=lambda idx, item: item)

        assert result == expected

    @pytest.mark.anyio
    async def test_raises_original_error_with_note_when_a_fetch_fails(self):
        error = ServiceError(500, "boom")
        fetch = make_fetch(errors={"b": error})

        with pytest.raises(ServiceError, match="boom") as exc_info:
            await fetch_all_or_raise(
                fetch, ["a", "b"], describe=lambda idx, item: f"item {idx} ({item})"
            )

        assert exc_info.value is error
        assert error.__notes__ == ["While fetching item 1 (b)"]

    @pytest.mark.anyio
    async def test_cancels_other_fetches_when_one_fails(self):
        fetch = make_fetch(delays={"a": 60}, errors={"b": ServiceError(500, "boom")})

        with anyio.fail_after(5):
            with pytest.raises(ServiceError, match="boom"):
                await fetch_all_or_raise(
                    fetch, ["a", "b"], describe=lambda idx, item: item
                )


class TestParseEsriError:
    def test_returns_none_when_no_error_key(self):
        response = make_response({"results": []})

        result = parse_esri_error(response)

        assert result is None

    @pytest.mark.parametrize(
        "code,exc_class",
        [
            (498, TokenExpiredError),
            (499, TokenMissingError),
            (403, AuthorizationError),
            (404, NotFoundError),
            (500, ServiceError),
            (999, ServiceError),
        ],
    )
    def test_maps_code_to_correct_exception_class(self, code, exc_class):
        body = {"error": {"code": code, "message": "test error", "details": []}}
        response = make_response(body)

        result = parse_esri_error(response)

        assert isinstance(result, exc_class)

    @pytest.mark.parametrize(
        "code,details,exc_class",
        [
            (
                400,
                ["Unable to find address for the specified location."],
                AddressNotFoundError,
            ),
            (
                400,
                ["The operation was attempted on an empty geometry."],
                ServiceError,
            ),
            (400, [], ServiceError),
            (
                500,
                ["Unable to find address for the specified location."],
                ServiceError,
            ),
        ],
        ids=["miss", "other-details", "no-details", "other-code"],
    )
    def test_returns_address_not_found_only_when_400_details_say_so(
        self, code, details, exc_class
    ):
        message = "Cannot perform query. Invalid query parameters."
        response = make_response(
            {"error": {"code": code, "message": message, "details": details}}
        )

        result = parse_esri_error(response)

        assert type(result) is exc_class

    def test_parsed_attributes_populated(self):
        body = {
            "error": {"code": 403, "message": "Access denied", "details": ["detail1"]}
        }
        response = make_response(body)

        result = parse_esri_error(response)

        assert result is not None
        assert result.code == 403
        assert result.message == "Access denied"
        assert result.details == ["detail1"]

    def test_raw_response_is_full_body(self):
        body = {"error": {"code": 403, "message": "Access denied", "details": []}}
        response = make_response(body)

        result = parse_esri_error(response)

        assert result is not None
        assert result.raw_response == body

    def test_missing_code_defaults_to_service_error(self):
        body = {"error": {"message": "Something broke"}}
        response = make_response(body)

        result = parse_esri_error(response)

        assert isinstance(result, ServiceError)
        assert result.code == -1

    def test_missing_message_defaults_to_unknown(self):
        body = {"error": {"code": 500}}
        response = make_response(body)

        result = parse_esri_error(response)

        assert result is not None
        assert result.message == "Unknown error"

    def test_missing_details_defaults_to_empty_list(self):
        body = {"error": {"code": 500, "message": "Error"}}
        response = make_response(body)

        result = parse_esri_error(response)

        assert result is not None
        assert result.details == []


class TestHandleEsriErrors:
    @pytest.mark.anyio
    async def test_returns_response_when_no_error(self):
        call = make_decorated_call({"results": []})

        result = await call()

        assert result.json() == {"results": []}

    @pytest.mark.anyio
    async def test_raises_on_esri_error_envelope(self):
        call = make_decorated_call(
            {"error": {"code": 498, "message": "Invalid token.", "details": []}}
        )

        with pytest.raises(TokenExpiredError):
            await call()

    @pytest.mark.anyio
    async def test_preserves_wrapped_function_name(self):
        @handle_esri_errors
        async def my_specific_function():
            return make_response({})

        assert my_specific_function.__name__ == "my_specific_function"

    @pytest.mark.anyio
    async def test_passes_args_and_kwargs_through(self):
        received = {}

        @handle_esri_errors
        async def mock_call(a, *, b):
            received["a"] = a
            received["b"] = b
            return make_response({})

        await mock_call(1, b=2)

        assert received == {"a": 1, "b": 2}
