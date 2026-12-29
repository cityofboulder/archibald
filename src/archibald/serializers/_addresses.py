"""Address preparation for a locator's geocoding endpoints."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from numbers import Integral, Real

import pandas as pd

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import ScreenRule


def addresses_to_frame(
    addresses: Sequence[str | Mapping | None] | pd.Series | pd.DataFrame,
) -> pd.DataFrame:
    """Return the input rows as a DataFrame, with their values unchanged.

    Args:
        addresses: Input that ``normalize_addresses`` accepts.

    Returns:
        One row per address. A list's frame has an ``address`` column for
        one-line addresses and a column per field for mappings. A Series keeps
        its index and its name, or is named ``address`` without one. A
        DataFrame comes back as a shallow copy.
    """
    if isinstance(addresses, pd.DataFrame):
        return addresses.copy(deep=False)
    if isinstance(addresses, pd.Series):
        return addresses.to_frame(
            "address" if addresses.name is None else addresses.name
        )

    rows = [
        address
        if isinstance(address, Mapping)
        else {"address": address}
        if isinstance(address, str)
        else {}
        for address in addresses
    ]
    frame = pd.DataFrame(rows, index=range(len(rows)))
    return frame if len(frame.columns) else frame.assign(address=None)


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


def normalize_addresses(
    addresses: Sequence[str | Mapping | None] | pd.Series | pd.DataFrame,
    *,
    address_column: Hashable | None = None,
    field_map: Mapping[Hashable, str] | None = None,
) -> list[str | dict[str, str]]:
    """Normalize many addresses, from any input ``geocode()`` takes.

    Each address is normalized with ``normalize_address``. One that is missing
    (None or NaN) becomes blank text.

    Args:
        addresses: A list of one-line addresses, or of mappings of the
            locator's address fields to values; a Series of one-line
            addresses; or a DataFrame.
        address_column: The DataFrame column that holds one-line addresses.
        field_map: The DataFrame columns that hold parts of an address, mapped
            to the locator's address fields: ``{"zip": "Postal"}``.

    Returns:
        One normalized address per input row, in order.

    Raises:
        InvalidParameterError: If addresses is a single address or an
            unsupported type, or has a value that isn't an address; the error
            names its position.
        InvalidParameterError: If addresses mixes one-line addresses and
            mappings.
        InvalidParameterError: If a DataFrame comes without exactly one of
            address_column and field_map, or either comes without a DataFrame.
        InvalidParameterError: If a column isn't in the DataFrame, or is there
            more than once.
        InvalidParameterError: If field_map is empty, or maps a column to
            something other than a field name, or two columns to one field.
    """
    if isinstance(addresses, (str, Mapping)):
        raise InvalidParameterError(
            "addresses must hold many addresses; use find_candidates() for one, or "
            "put it in a list."
        )
    values: list
    if isinstance(addresses, pd.DataFrame):
        values = _addresses_from_columns(addresses, address_column, field_map)
    elif address_column is not None or field_map is not None:
        raise InvalidParameterError(
            "address_column and field_map only apply to a DataFrame, got "
            f"{type(addresses).__name__}."
        )
    elif isinstance(addresses, (pd.Series, Sequence)):
        values = list(addresses)
    else:
        raise InvalidParameterError(
            "addresses must be a list, a Series or a DataFrame, got "
            f"{type(addresses).__name__}."
        )

    if len({isinstance(v, str) for v in values if isinstance(v, (str, Mapping))}) > 1:
        raise InvalidParameterError(
            "addresses must be all one-line addresses or all mappings, not both."
        )

    normalized = []
    for position, value in enumerate(values):
        if pd.api.types.is_scalar(value) and pd.isna(value):
            value = ""
        try:
            normalized.append(normalize_address(value))
        except InvalidParameterError as exc:
            raise InvalidParameterError(
                f"Invalid address at position {position}: {exc}"
            ) from exc
    return normalized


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


def _addresses_from_columns(
    frame: pd.DataFrame,
    address_column: Hashable | None,
    field_map: Mapping[Hashable, str] | None,
) -> list:
    """Return each row's address from the columns that hold it, not normalized.

    Args:
        frame: The input rows.
        address_column: The column of one-line addresses.
        field_map: Columns mapped to the locator's address fields.

    Raises:
        InvalidParameterError: If not exactly one of address_column and
            field_map is given, or either is invalid.
    """
    if (address_column is None) == (field_map is None):
        raise InvalidParameterError(
            "A DataFrame needs either address_column for single line inputs or "
            "field_map for parsed inputs, and not both."
        )
    if field_map is None:
        columns = [address_column]
    else:
        columns = list(field_map)
        names = list(field_map.values())
        if not names or not all(isinstance(n, str) and n.strip() for n in names):
            raise InvalidParameterError(
                "field_map must map one or more columns to address field names, as "
                f"{{column: field}}; got {field_map!r}."
            )
        if len({n.strip().lower() for n in names}) < len(names):
            raise InvalidParameterError(
                f"field_map maps more than one column to the same field: {field_map!r}."
            )

    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise InvalidParameterError(f"Columns {missing} are not in the DataFrame.")
    repeated = [c for c in columns if (frame.columns == c).sum() > 1]
    if repeated:
        raise InvalidParameterError(
            f"Columns {repeated} are in the DataFrame more than once."
        )

    if field_map is None:
        return list(frame[address_column])
    fields = [name.strip() for name in field_map.values()]
    return [dict(zip(fields, values)) for values in zip(*(frame[c] for c in columns))]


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
