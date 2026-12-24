"""Simple-name tables for a locator's geocoding endpoints."""

from __future__ import annotations

ESRI_PREFERRED_LABELS: dict[str, str] = {
    "local_city": "localCity",
    "matched_city": "matchedCity",
    "postal_city": "postalCity",
    "matched_street": "matchedStreet",
    "primary_street": "primaryStreet",
}
