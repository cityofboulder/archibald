"""Tests for DirectoryOperation."""

import pytest

from archibald.exceptions import InvalidParameterError, ServiceError
from archibald.models import DirectoryListing
from tests.helpers import (
    DIRECTORY_BODIES,
    REST_SERVICES_URL,
    SERVER_ROOT_URL,
    make_directory_server,
    make_service_info,
)


class TestExecute:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "folder,expected_url",
        [
            (None, f"{REST_SERVICES_URL}?f=json"),
            ("osmp", f"{REST_SERVICES_URL}/osmp?f=json"),
        ],
        ids=["root", "folder"],
    )
    async def test_requests_listing_once_when_executed(
        self, directory_operation, sent_requests, folder, expected_url
    ):
        await directory_operation.execute(folder)

        assert [str(request.url) for request in sent_requests] == [expected_url]

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body,expected",
        [
            (
                {
                    "folders": ["osmp"],
                    "services": [{"name": "Locator", "type": "GeocodeServer"}],
                },
                DirectoryListing(
                    folders=("osmp",),
                    services=(make_service_info("Locator", "GeocodeServer"),),
                ),
            ),
            (
                {"services": [{"name": "Trails", "type": "FeatureServer"}]},
                DirectoryListing(folders=(), services=(make_service_info("Trails"),)),
            ),
        ],
        ids=["enterprise_root", "agol_root_without_folders"],
    )
    async def test_returns_parsed_listing_when_server_answers(
        self, directory_operation, response_body, expected
    ):
        result = await directory_operation.execute()

        assert result == expected

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "folder",
        ["../../admin", "osmp?token=x", "öffentlich"],
        ids=["traversal", "query", "non_ascii"],
    )
    async def test_raises_invalid_parameter_error_without_request_when_folder_is_malformed(
        self, directory_operation, sent_requests, folder
    ):
        with pytest.raises(InvalidParameterError, match="Invalid folder"):
            await directory_operation.execute(folder)

        assert sent_requests == []

    @pytest.mark.anyio
    async def test_raises_invalid_parameter_error_without_request_when_folder_and_all_folders(
        self, directory_operation, sent_requests
    ):
        with pytest.raises(InvalidParameterError, match="lists from the root only"):
            await directory_operation.execute("osmp", all_folders=True)

        assert sent_requests == []


class TestExecuteAllFolders:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [make_directory_server(DIRECTORY_BODIES)],
        ids=["two_folders"],
    )
    async def test_combines_root_and_folder_services_when_every_folder_is_readable(
        self, directory_operation
    ):
        result = await directory_operation.execute(all_folders=True)

        assert result == DirectoryListing(
            folders=("osmp", "parks"),
            services=(
                make_service_info("Locator", "GeocodeServer"),
                make_service_info("osmp/Trails"),
                make_service_info("parks/Trees", "MapServer"),
            ),
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [
            make_directory_server(
                {
                    **DIRECTORY_BODIES,
                    "osmp": {"error": {"code": 499, "message": "Token Required"}},
                    "parks": {"error": {"code": 403, "message": "Forbidden"}},
                }
            )
        ],
        ids=["499_and_403"],
    )
    async def test_skips_and_names_folders_when_they_refuse_the_caller(
        self, directory_operation
    ):
        result = await directory_operation.execute(all_folders=True)

        assert result == DirectoryListing(
            folders=("osmp", "parks"),
            services=(make_service_info("Locator", "GeocodeServer"),),
            inaccessible_folders=("osmp", "parks"),
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "response_body",
        [
            make_directory_server(
                {
                    **DIRECTORY_BODIES,
                    "parks": {"error": {"code": 500, "message": "Server error"}},
                }
            )
        ],
        ids=["500"],
    )
    async def test_raises_error_naming_folder_when_folder_fails_otherwise(
        self, directory_operation
    ):
        with pytest.raises(ServiceError, match="Server error") as exc_info:
            await directory_operation.execute(all_folders=True)

        assert exc_info.value.__notes__ == [
            f"While fetching folder 'parks' on {SERVER_ROOT_URL}"
        ]
