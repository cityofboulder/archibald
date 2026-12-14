"""Tests for GroupInfo."""

import pytest

from archibald.exceptions import ServiceError
from archibald.models import GroupInfo
from tests.helpers import GROUP_ID, make_group_json


class TestFromEsri:
    def test_parses_every_field_when_group_json_is_complete(self, group_json):
        result = GroupInfo._from_esri(group_json, caller_role="member")

        assert result == GroupInfo(
            id=GROUP_ID,
            title="Open Data",
            owner="publisher",
            access="public",
            snippet="Shared open datasets.",
            tags=("Hub Group", "Open Data"),
            caller_role="member",
        )

    @pytest.mark.parametrize(
        "key,value,expected",
        [
            ("snippet", None, None),
            ("snippet", "", None),
            ("tags", None, ()),
            ("tags", ["", "IT"], ("IT",)),
        ],
        ids=["null_snippet", "empty_snippet", "null_tags", "empty_tag"],
    )
    def test_drops_empty_value_when_optional_field_is_unset(self, key, value, expected):
        result = GroupInfo._from_esri(
            make_group_json(**{key: value}), caller_role="other"
        )

        assert getattr(result, key) == expected

    def test_raises_service_error_naming_keys_when_required_keys_are_missing(
        self, group_json
    ):
        del group_json["title"], group_json["access"]

        with pytest.raises(
            ServiceError,
            match=r"Group JSON is missing required keys \['access', 'title'\]",
        ) as excinfo:
            GroupInfo._from_esri(group_json, caller_role="member")

        assert excinfo.value.code == -1
        assert excinfo.value.raw_response is group_json
