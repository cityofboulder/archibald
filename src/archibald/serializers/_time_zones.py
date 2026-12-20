"""Map ESRI time references to time zones.

The Windows table in ``zone_from_time_reference`` pairs each Windows zone name with its
IANA zone, from CLDR 47 ``windowsZones.xml`` (the ``territory="001"`` rows), and its base
UTC offset in minutes, from the Windows time zone registry (build 26100).
"""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd


def layer_zone(metadata: dict, reference: dict | None) -> tzinfo | None:
    """Return the zone a layer's dates are stored in, per one of its time references.

    Args:
        metadata: The layer's metadata JSON.
        reference: The time reference to read: the layer's
            ``dateFieldsTimeReference`` or ``editFieldsInfo``'s.

    Returns:
        None when the layer says its dates are in an unknown zone
        (``datesInUnknownTimezone``); else ``zone_from_time_reference(reference)``.
    """
    if metadata.get("datesInUnknownTimezone"):
        return None
    return zone_from_time_reference(reference)


def wall_ms_to_utc_ms(values: list, zone: tzinfo) -> list[int | None]:
    """Convert epoch ms that encode wall times in ``zone`` to true UTC epoch ms.

    A wall time in the repeated fall-back hour converts to the earlier
    instant; the true one can't be recovered.

    Args:
        values: Epoch ms whose UTC reading is a wall time in ``zone``; None
            for a null.
        zone: The zone the wall times are in.

    Returns:
        UTC epoch ms, in the same order; None where the value was None.
    """
    wall = pd.to_datetime(pd.Series(values, dtype="float64"), unit="ms")
    instants = wall.dt.tz_localize(zone, ambiguous=np.ones(len(wall), dtype=bool))
    ms = (instants - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(1, unit="ms")
    return [None if pd.isna(v) else int(v) for v in ms]


def zone_from_time_reference(reference: dict | None) -> tzinfo | None:
    """Return the zone an ESRI ``dateFieldsTimeReference`` names.

    ``timeZoneIANA`` wins when present. Otherwise the Windows ``timeZone`` name is
    looked up: with ``respectsDaylightSaving`` true it maps to its IANA zone; with it
    false, to the zone's fixed Windows base offset, as the server applies it:
    ``Etc/GMT±N`` for whole hours, else a ``datetime.timezone``.

    Args:
        reference: The time reference from layer metadata, or None.

    Returns:
        ``ZoneInfo("UTC")`` for a missing, null or UTC reference; the named zone or
        fixed offset; or None for a name the table or the zone database doesn't know.
    """
    windows_zones = {
        "AUS Central Standard Time": ("Australia/Darwin", 570),
        "AUS Eastern Standard Time": ("Australia/Sydney", 600),
        "Afghanistan Standard Time": ("Asia/Kabul", 270),
        "Alaskan Standard Time": ("America/Anchorage", -540),
        "Aleutian Standard Time": ("America/Adak", -600),
        "Altai Standard Time": ("Asia/Barnaul", 420),
        "Arab Standard Time": ("Asia/Riyadh", 180),
        "Arabian Standard Time": ("Asia/Dubai", 240),
        "Arabic Standard Time": ("Asia/Baghdad", 180),
        "Argentina Standard Time": ("America/Buenos_Aires", -180),
        "Astrakhan Standard Time": ("Europe/Astrakhan", 240),
        "Atlantic Standard Time": ("America/Halifax", -240),
        "Aus Central W. Standard Time": ("Australia/Eucla", 525),
        "Azerbaijan Standard Time": ("Asia/Baku", 240),
        "Azores Standard Time": ("Atlantic/Azores", -60),
        "Bahia Standard Time": ("America/Bahia", -180),
        "Bangladesh Standard Time": ("Asia/Dhaka", 360),
        "Belarus Standard Time": ("Europe/Minsk", 180),
        "Bougainville Standard Time": ("Pacific/Bougainville", 660),
        "Canada Central Standard Time": ("America/Regina", -360),
        "Cape Verde Standard Time": ("Atlantic/Cape_Verde", -60),
        "Caucasus Standard Time": ("Asia/Yerevan", 240),
        "Cen. Australia Standard Time": ("Australia/Adelaide", 570),
        "Central America Standard Time": ("America/Guatemala", -360),
        "Central Asia Standard Time": ("Asia/Bishkek", 360),
        "Central Brazilian Standard Time": ("America/Cuiaba", -240),
        "Central Europe Standard Time": ("Europe/Budapest", 60),
        "Central European Standard Time": ("Europe/Warsaw", 60),
        "Central Pacific Standard Time": ("Pacific/Guadalcanal", 660),
        "Central Standard Time": ("America/Chicago", -360),
        "Central Standard Time (Mexico)": ("America/Mexico_City", -360),
        "Chatham Islands Standard Time": ("Pacific/Chatham", 765),
        "China Standard Time": ("Asia/Shanghai", 480),
        "Cuba Standard Time": ("America/Havana", -300),
        "Dateline Standard Time": ("Etc/GMT+12", -720),
        "E. Africa Standard Time": ("Africa/Nairobi", 180),
        "E. Australia Standard Time": ("Australia/Brisbane", 600),
        "E. Europe Standard Time": ("Europe/Chisinau", 120),
        "E. South America Standard Time": ("America/Sao_Paulo", -180),
        "Easter Island Standard Time": ("Pacific/Easter", -360),
        "Eastern Standard Time": ("America/New_York", -300),
        "Eastern Standard Time (Mexico)": ("America/Cancun", -300),
        "Egypt Standard Time": ("Africa/Cairo", 120),
        "Ekaterinburg Standard Time": ("Asia/Yekaterinburg", 300),
        "FLE Standard Time": ("Europe/Kiev", 120),
        "Fiji Standard Time": ("Pacific/Fiji", 720),
        "GMT Standard Time": ("Europe/London", 0),
        "GTB Standard Time": ("Europe/Bucharest", 120),
        "Georgian Standard Time": ("Asia/Tbilisi", 240),
        "Greenland Standard Time": ("America/Godthab", -120),
        "Greenwich Standard Time": ("Atlantic/Reykjavik", 0),
        "Haiti Standard Time": ("America/Port-au-Prince", -300),
        "Hawaiian Standard Time": ("Pacific/Honolulu", -600),
        "India Standard Time": ("Asia/Calcutta", 330),
        "Iran Standard Time": ("Asia/Tehran", 210),
        "Israel Standard Time": ("Asia/Jerusalem", 120),
        "Jordan Standard Time": ("Asia/Amman", 180),
        "Kaliningrad Standard Time": ("Europe/Kaliningrad", 120),
        "Korea Standard Time": ("Asia/Seoul", 540),
        "Libya Standard Time": ("Africa/Tripoli", 120),
        "Line Islands Standard Time": ("Pacific/Kiritimati", 840),
        "Lord Howe Standard Time": ("Australia/Lord_Howe", 630),
        "Magadan Standard Time": ("Asia/Magadan", 660),
        "Magallanes Standard Time": ("America/Punta_Arenas", -180),
        "Marquesas Standard Time": ("Pacific/Marquesas", -570),
        "Mauritius Standard Time": ("Indian/Mauritius", 240),
        "Middle East Standard Time": ("Asia/Beirut", 120),
        "Montevideo Standard Time": ("America/Montevideo", -180),
        "Morocco Standard Time": ("Africa/Casablanca", 0),
        "Mountain Standard Time": ("America/Denver", -420),
        "Mountain Standard Time (Mexico)": ("America/Mazatlan", -420),
        "Myanmar Standard Time": ("Asia/Rangoon", 390),
        "N. Central Asia Standard Time": ("Asia/Novosibirsk", 420),
        "Namibia Standard Time": ("Africa/Windhoek", 120),
        "Nepal Standard Time": ("Asia/Katmandu", 345),
        "New Zealand Standard Time": ("Pacific/Auckland", 720),
        "Newfoundland Standard Time": ("America/St_Johns", -210),
        "Norfolk Standard Time": ("Pacific/Norfolk", 660),
        "North Asia East Standard Time": ("Asia/Irkutsk", 480),
        "North Asia Standard Time": ("Asia/Krasnoyarsk", 420),
        "North Korea Standard Time": ("Asia/Pyongyang", 540),
        "Omsk Standard Time": ("Asia/Omsk", 360),
        "Pacific SA Standard Time": ("America/Santiago", -240),
        "Pacific Standard Time": ("America/Los_Angeles", -480),
        "Pacific Standard Time (Mexico)": ("America/Tijuana", -480),
        "Pakistan Standard Time": ("Asia/Karachi", 300),
        "Paraguay Standard Time": ("America/Asuncion", -180),
        "Qyzylorda Standard Time": ("Asia/Qyzylorda", 300),
        "Romance Standard Time": ("Europe/Paris", 60),
        "Russia Time Zone 10": ("Asia/Srednekolymsk", 660),
        "Russia Time Zone 11": ("Asia/Kamchatka", 720),
        "Russia Time Zone 3": ("Europe/Samara", 240),
        "Russian Standard Time": ("Europe/Moscow", 180),
        "SA Eastern Standard Time": ("America/Cayenne", -180),
        "SA Pacific Standard Time": ("America/Bogota", -300),
        "SA Western Standard Time": ("America/La_Paz", -240),
        "SE Asia Standard Time": ("Asia/Bangkok", 420),
        "Saint Pierre Standard Time": ("America/Miquelon", -180),
        "Sakhalin Standard Time": ("Asia/Sakhalin", 660),
        "Samoa Standard Time": ("Pacific/Apia", 780),
        "Sao Tome Standard Time": ("Africa/Sao_Tome", 0),
        "Saratov Standard Time": ("Europe/Saratov", 240),
        "Singapore Standard Time": ("Asia/Singapore", 480),
        "South Africa Standard Time": ("Africa/Johannesburg", 120),
        "South Sudan Standard Time": ("Africa/Juba", 120),
        "Sri Lanka Standard Time": ("Asia/Colombo", 330),
        "Sudan Standard Time": ("Africa/Khartoum", 120),
        "Syria Standard Time": ("Asia/Damascus", 180),
        "Taipei Standard Time": ("Asia/Taipei", 480),
        "Tasmania Standard Time": ("Australia/Hobart", 600),
        "Tocantins Standard Time": ("America/Araguaina", -180),
        "Tokyo Standard Time": ("Asia/Tokyo", 540),
        "Tomsk Standard Time": ("Asia/Tomsk", 420),
        "Tonga Standard Time": ("Pacific/Tongatapu", 780),
        "Transbaikal Standard Time": ("Asia/Chita", 540),
        "Turkey Standard Time": ("Europe/Istanbul", 180),
        "Turks And Caicos Standard Time": ("America/Grand_Turk", -300),
        "US Eastern Standard Time": ("America/Indianapolis", -300),
        "US Mountain Standard Time": ("America/Phoenix", -420),
        "UTC": ("Etc/UTC", 0),
        "UTC+12": ("Etc/GMT-12", 720),
        "UTC+13": ("Etc/GMT-13", 780),
        "UTC-02": ("Etc/GMT+2", -120),
        "UTC-08": ("Etc/GMT+8", -480),
        "UTC-09": ("Etc/GMT+9", -540),
        "UTC-11": ("Etc/GMT+11", -660),
        "Ulaanbaatar Standard Time": ("Asia/Ulaanbaatar", 480),
        "Venezuela Standard Time": ("America/Caracas", -240),
        "Vladivostok Standard Time": ("Asia/Vladivostok", 600),
        "Volgograd Standard Time": ("Europe/Volgograd", 180),
        "W. Australia Standard Time": ("Australia/Perth", 480),
        "W. Central Africa Standard Time": ("Africa/Lagos", 60),
        "W. Europe Standard Time": ("Europe/Berlin", 60),
        "W. Mongolia Standard Time": ("Asia/Hovd", 420),
        "West Asia Standard Time": ("Asia/Tashkent", 300),
        "West Bank Standard Time": ("Asia/Hebron", 120),
        "West Pacific Standard Time": ("Pacific/Port_Moresby", 600),
        "Yakutsk Standard Time": ("Asia/Yakutsk", 540),
        "Yukon Standard Time": ("America/Whitehorse", -420),
    }
    if not reference:
        return ZoneInfo("UTC")
    iana = reference.get("timeZoneIANA")
    if iana:
        return _zone(iana)
    name = reference.get("timeZone")
    if not name or name == "UTC":
        return ZoneInfo("UTC")
    if name not in windows_zones:
        return None
    iana, base_minutes = windows_zones[name]
    if reference.get("respectsDaylightSaving"):
        return _zone(iana)
    hours, remainder = divmod(base_minutes, 60)
    if remainder:
        return timezone(timedelta(minutes=base_minutes))
    return ZoneInfo("UTC") if hours == 0 else ZoneInfo(f"Etc/GMT{-hours:+d}")


def _zone(key: str) -> ZoneInfo | None:
    """Return the zone for an IANA key, ``ZoneInfo("UTC")`` for any UTC alias, or None if unknown."""
    if key in ("UTC", "Etc/UTC"):
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError):
        return None
