"""Address preparation for a locator's geocoding endpoints."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping
from numbers import Integral, Real

import pandas as pd

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import ScreenRule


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
    if text.isascii() and text.isprintable():
        return " ".join(text.split())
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
        text = _normalize_field(name, value)
        if text:
            fields[name] = text
    return fields


def screen_address(
    address: str | Mapping[str, str],
    rules: Collection[ScreenRule],
    *,
    street_field: str,
    connectors: Iterable[str],
) -> tuple[ScreenRule, str] | None:
    """Find the first screening rule that applies to an address.

    ``empty`` looks at the whole address. The other rules look at a one-line
    address or, for a mapping, at its street field, and pass when that is
    blank.

    Args:
        address: The address, already normalized.
        rules: The rules to check. Their order doesn't matter.
        street_field: Name of the mapping's street field.
        connectors: What the locator reads as joining two streets, e.g.
            ``"&"`` and ``"and"``.

    Returns:
        The rule and why it applies, or None when none does.
    """
    text = address if isinstance(address, str) else address.get(street_field, "")
    checks: dict[ScreenRule, tuple[Callable[[], bool], str]] = {
        "empty": (lambda: _is_empty(address), "Address is blank."),
        "po_box": (
            lambda: _is_po_box(text),
            "Address is a PO box or other mail-only address.",
        ),
        "numeric_only": (
            lambda: _is_numeric_only(text),
            "Address is only a number.",
        ),
        "alpha_only": (
            lambda: _is_alpha_only(text, connectors),
            "Address has no number and isn't an intersection.",
        ),
    }
    for rule, (applies, reason) in checks.items():
        if rule in rules and applies():
            return rule, reason
    return None


def _is_alpha_only(text: str, connectors: Iterable[str]) -> bool:
    """Whether text has no digits and isn't an intersection; False when blank."""
    return (
        bool(text)
        and not any(char.isdecimal() for char in text)
        and not _is_intersection(text, connectors)
    )


def _is_empty(address: str | Mapping[str, str]) -> bool:
    """Whether a normalized address has no text, or no fields."""
    return not address


def _is_intersection(text: str, connectors: Iterable[str]) -> bool:
    """Whether text has one of the connectors; a word must stand alone."""
    return any(
        re.search(
            rf"\b{re.escape(connector)}\b"
            if connector.isalnum()
            else re.escape(connector),
            text,
            re.IGNORECASE,
        )
        for connector in connectors
    )


def _is_numeric_only(text: str) -> bool:
    """Whether text is only digits, and not as many as a ZIP or ZIP+4 has."""
    return text.isdecimal() and len(text) not in (5, 9)


def _is_po_box(text: str) -> bool:
    """Whether text has a PO box, numbered box, PMB or general delivery.

    Rural route and highway contract addresses are caught by their box number.
    """
    patterns = (
        r"\bp\.?\s?o\.?\s?box(?![a-z])",
        r"\bp\.?o\.?b\b",
        r"\bpost office box\b",
        r"\b(?:box|pmb)\s*(?:#|no\.?)?\s*\d",
        r"\bgeneral delivery\b",
    )
    return re.search("|".join(patterns), text, re.IGNORECASE) is not None


def _normalize_field(name: str, value: object) -> str:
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
