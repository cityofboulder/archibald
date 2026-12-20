"""Tests for time reference → zone mapping in _time_zones.py."""

from __future__ import annotations

from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from archibald.serializers._time_zones import (
    wall_ms_to_utc_ms,
    zone_from_time_reference,
)
from tests.helpers import epoch_ms


class TestZoneFromTimeReference:
    @pytest.mark.parametrize(
        "reference,expected",
        [
            (None, ZoneInfo("UTC")),
            ({}, ZoneInfo("UTC")),
            ({"timeZone": "UTC"}, ZoneInfo("UTC")),
            (
                {
                    "timeZone": "UTC",
                    "timeZoneIANA": "Etc/UTC",
                    "respectsDaylightSaving": False,
                },
                ZoneInfo("UTC"),
            ),
            (
                {
                    "timeZone": "Mountain Standard Time",
                    "timeZoneIANA": "America/Denver",
                    "respectsDaylightSaving": True,
                },
                ZoneInfo("America/Denver"),
            ),
            (
                {
                    "timeZone": "Mountain Standard Time",
                    "timeZoneIANA": "Etc/GMT+7",
                    "respectsDaylightSaving": False,
                },
                ZoneInfo("Etc/GMT+7"),
            ),
            (
                {"timeZone": "Eastern Standard Time", "respectsDaylightSaving": True},
                ZoneInfo("America/New_York"),
            ),
            (
                {"timeZone": "Mountain Standard Time", "respectsDaylightSaving": False},
                ZoneInfo("Etc/GMT+7"),
            ),
            (
                {
                    "timeZone": "AUS Eastern Standard Time",
                    "respectsDaylightSaving": False,
                },
                ZoneInfo("Etc/GMT-10"),
            ),
            (
                {"timeZone": "GMT Standard Time", "respectsDaylightSaving": False},
                ZoneInfo("UTC"),
            ),
            (
                {"timeZone": "India Standard Time", "respectsDaylightSaving": False},
                timezone(timedelta(hours=5, minutes=30)),
            ),
            (
                {
                    "timeZone": "Newfoundland Standard Time",
                    "respectsDaylightSaving": False,
                },
                timezone(-timedelta(hours=3, minutes=30)),
            ),
        ],
        ids=[
            "none",
            "empty",
            "windows_utc",
            "iana_etc_utc",
            "iana_with_daylight_saving",
            "iana_fixed_offset",
            "windows_with_daylight_saving",
            "windows_without_daylight_saving",
            "windows_without_daylight_saving_east",
            "windows_without_daylight_saving_zero_offset",
            "windows_without_daylight_saving_half_hour",
            "windows_without_daylight_saving_negative_half_hour",
        ],
    )
    def test_returns_zone_when_reference_is_known(self, reference, expected):
        zone = zone_from_time_reference(reference)

        assert zone == expected

    @pytest.mark.parametrize(
        "reference",
        [
            {"timeZone": "Nowhere Standard Time", "respectsDaylightSaving": True},
            {"timeZone": "Nowhere Standard Time", "respectsDaylightSaving": False},
            {"timeZone": "UTC", "timeZoneIANA": "Nowhere/Zone"},
        ],
        ids=["unknown_windows_name", "unknown_windows_name_fixed", "unknown_iana"],
    )
    def test_returns_none_when_name_is_unknown(self, reference):
        zone = zone_from_time_reference(reference)

        assert zone is None

    def test_prefers_iana_when_windows_name_maps_to_fixed_offset(self):
        reference = {
            "timeZone": "India Standard Time",
            "timeZoneIANA": "Asia/Kolkata",
            "respectsDaylightSaving": False,
        }

        zone = zone_from_time_reference(reference)

        assert zone == ZoneInfo("Asia/Kolkata")


class TestWallMsToUtcMs:
    @pytest.mark.parametrize(
        "wall,zone,expected",
        [
            (
                "2024-03-05T13:45:30.499",
                ZoneInfo("America/Denver"),
                "2024-03-05T20:45:30.499",
            ),
            ("2024-07-05T13:45:30", ZoneInfo("America/Denver"), "2024-07-05T19:45:30"),
            ("2024-11-03T01:30:00", ZoneInfo("America/Denver"), "2024-11-03T07:30:00"),
            (
                "2024-01-01T12:00:00",
                timezone(timedelta(hours=5, minutes=30)),
                "2024-01-01T06:30:00",
            ),
        ],
        ids=["winter", "summer", "fall_back_hour_earlier_instant", "fixed_half_hour"],
    )
    def test_returns_utc_instant_when_value_is_wall_time(self, wall, zone, expected):
        utc = wall_ms_to_utc_ms([epoch_ms(wall)], zone)

        assert utc == [epoch_ms(expected)]

    def test_keeps_nulls_when_values_have_nulls(self):
        values = [None, epoch_ms("2024-03-05T13:45:30"), None]

        utc = wall_ms_to_utc_ms(values, ZoneInfo("America/Denver"))

        assert utc == [None, epoch_ms("2024-03-05T20:45:30"), None]
