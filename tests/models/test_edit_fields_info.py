"""Tests for the EditFieldsInfo model."""

from zoneinfo import ZoneInfo

import pytest

from archibald.models import EditFieldsInfo
from tests.helpers import (
    DENVER_TIME_REFERENCE,
    EDIT_FIELDS_INFO,
    UTC_TIME_REFERENCE,
    make_layer_metadata,
)


class TestFromMetadata:
    @pytest.mark.parametrize(
        "metadata",
        [make_layer_metadata(), {**make_layer_metadata(), "editFieldsInfo": None}],
        ids=["absent", "null"],
    )
    def test_returns_none_when_editor_tracking_is_off(self, metadata):
        info = EditFieldsInfo.from_metadata(metadata)

        assert info is None

    def test_reads_field_names_when_editor_tracking_is_on(self):
        metadata = make_layer_metadata(edit_fields_info=EDIT_FIELDS_INFO)

        info = EditFieldsInfo.from_metadata(metadata)

        assert info == EditFieldsInfo(
            creation_date_field="created_date",
            creator_field="created_user",
            edit_date_field="last_edited_date",
            editor_field="last_edited_user",
            time_zone=ZoneInfo("UTC"),
        )

    @pytest.mark.parametrize(
        "edit_reference,expected",
        [
            (UTC_TIME_REFERENCE, ZoneInfo("UTC")),
            (None, ZoneInfo("America/Denver")),
        ],
        ids=["own_reference", "falls_back_to_layer"],
    )
    def test_time_zone_follows_reference_when_layer_zone_differs(
        self, edit_reference, expected
    ):
        metadata = make_layer_metadata(
            date_fields_time_reference=DENVER_TIME_REFERENCE,
            edit_fields_info={
                **EDIT_FIELDS_INFO,
                "dateFieldsTimeReference": edit_reference,
            },
        )

        info = EditFieldsInfo.from_metadata(metadata)

        assert info is not None
        assert info.time_zone == expected

    def test_time_zone_is_none_when_dates_are_in_unknown_timezone(self):
        metadata = make_layer_metadata(
            edit_fields_info={
                **EDIT_FIELDS_INFO,
                "dateFieldsTimeReference": UTC_TIME_REFERENCE,
            },
            dates_in_unknown_timezone=True,
        )

        info = EditFieldsInfo.from_metadata(metadata)

        assert info is not None
        assert info.time_zone is None
