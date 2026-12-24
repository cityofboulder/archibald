"""Address preparation for a locator's geocoding endpoints."""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Mapping
from numbers import Integral, Real

import pandas as pd

from archibald.exceptions import InvalidParameterError


def clean_text(text: str) -> str:
    """Remove invisible characters from text and tidy its whitespace.

    They can lower a locator's score or lead it to the wrong place. Visible
    characters are never changed.

    Args:
        text: An address, or part of one.

    Returns:
        The text without formatting characters (zero-width spaces, soft
        hyphens, byte order marks), except the two joiners that some languages
        spell with. Each control character, and each run of whitespace,
        becomes one space; none are left at the ends.
    """
    joiners = "\u200c\u200d"
    replacements = {"Cc": " ", "Cf": ""}
    cleaned = "".join(
        char if char in joiners else replacements.get(unicodedata.category(char), char)
        for char in text
    )
    return " ".join(cleaned.split())


def normalize_address(address: str | Mapping) -> str | dict[str, str]:
    """Clean an address's text and turn its field values into text.

    Text is cleaned by ``clean_text``. Lost leading zeros, as in a ZIP read as
    a number, are not restored.

    Args:
        address: A one-line address, or a mapping of the locator's address
            fields to values.

    Returns:
        A str for a one-line address, which may be blank. For a mapping, a
        dict without its blank, None and NaN fields, which may be empty; a
        whole-number float loses its decimals (``80302.0`` → ``"80302"``).

    Raises:
        InvalidParameterError: If address is not a str or a mapping.
        InvalidParameterError: If a field name is not a str, or a field value
            is not a str, a number, None or NaN.
    """
    if isinstance(address, str):
        return clean_text(address)
    if not isinstance(address, Mapping):
        raise InvalidParameterError(
            "address must be a str or a mapping of address fields, got "
            f"{type(address).__name__}."
        )

    fields = {}
    for name, value in address.items():
        if not isinstance(name, str):
            raise InvalidParameterError(
                f"Address field names must be str, got {name!r}."
            )
        text = _field_text(name, value)
        if text:
            fields[name] = text
    return fields


def _field_text(name: str, value: object) -> str:
    """Return an address field's value as text, blank when it is missing.

    Args:
        name: The field's name, quoted in the error.
        value: The field's value.

    Raises:
        InvalidParameterError: If value is not a str, a number, None or NaN.
    """
    if value is None or value is pd.NA:
        return ""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, Integral) and not isinstance(value, bool):
        return str(int(value))
    if isinstance(value, Real) and not isinstance(value, bool):
        number = float(value)
        if math.isnan(number):
            return ""
        return str(int(number)) if number.is_integer() else str(number)
    raise InvalidParameterError(
        f"Address field {name!r} must be a str or a number, got {value!r}."
    )
