"""FieldsResult: wraps layer field definitions from ESRI metadata."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from archibald.exceptions import InvalidParameterError

_ESRI_FIELD_TYPES = [
    "esriFieldTypeSmallInteger",
    "esriFieldTypeInteger",
    "esriFieldTypeBigInteger",
    "esriFieldTypeOID",
    "esriFieldTypeSingle",
    "esriFieldTypeDouble",
    "esriFieldTypeDate",
    "esriFieldTypeDateOnly",
    "esriFieldTypeTimeOnly",
    "esriFieldTypeTimestampOffset",
    "esriFieldTypeGUID",
    "esriFieldTypeGlobalID",
    "esriFieldTypeXML",
    "esriFieldTypeString",
    "esriFieldTypeGeometry",
    "esriFieldTypeBlob",
    "esriFieldTypeRaster",
]


@dataclass
class FieldsResult:
    """Layer field definitions and metadata from ESRI response.

    Provides access to field names (all or editable-only) and field definitions
    as a DataFrame.
    """

    fields: list[dict]

    @property
    def names(self) -> list[str]:
        """All field names in definition order."""
        return [f["name"] for f in self.fields]

    @property
    def field_type_map(self) -> dict[str, str]:
        """Mapping of field names to their ESRI type strings."""
        return {f["name"]: f["type"] for f in self.fields}

    @property
    def domain_maps(self) -> dict[str, dict]:
        """Return code↔name lookup tables for all coded-value domain fields.

        Returns a dict keyed by field name. Each value contains:
        - ``"to_name"``: maps raw domain codes to human-readable names.
        - ``"to_code"``: maps human-readable names back to raw codes.

        Fields without a ``codedValue`` domain are omitted.
        """
        result: dict[str, dict] = {}
        for f in self.fields:
            domain = f.get("domain")
            if domain and domain.get("type") == "codedValue":
                cvs = domain.get("codedValues", [])
                result[f["name"]] = {
                    "to_name": {cv["code"]: cv["name"] for cv in cvs},
                    "to_code": {cv["name"]: cv["code"] for cv in cvs},
                }
        return result

    def filter(
        self,
        *,
        names: list[str] | None = None,
        types: list[str] | str | None = None,
        editable: bool | None = None,
        nullable: bool | None = None,
    ) -> FieldsResult:
        """Return a new FieldsResult matching all supplied criteria.

        ``names`` and ``types`` are mutually exclusive. Boolean filters
        (``editable``, ``nullable``) may be combined with either.

        Args:
            names: Retain only fields whose name is in this list.
            types: Retain only fields whose ESRI type matches. Accepts a
                single type string or a list of type strings. Types align with
                ESRI field types from the REST API, e.g. "esriFieldTypeString",
                "esriFieldTypeInteger", etc.
            editable: If True, retain only editable fields; if False, only
                non-editable.
            nullable: If True, retain only nullable fields; if False, only
                non-nullable. Fields without a ``nullable`` key are treated
                as nullable.

        Returns:
            A new FieldsResult containing only the fields that satisfy every
            supplied criterion.

        Raises:
            InvalidParameterError: If both ``names`` and ``types`` are provided.
            InvalidParameterError: If any value in ``types`` is not a valid ESRI field type.
        """
        if names is not None and types is not None:
            raise InvalidParameterError("names and types cannot be specified together.")

        if types is not None:
            type_values = [types] if isinstance(types, str) else list(types)
            invalid = [t for t in type_values if t not in _ESRI_FIELD_TYPES]
            if invalid:
                raise InvalidParameterError(
                    f"Invalid ESRI type(s): {', '.join(sorted(invalid))}. "
                    "Field types must match standard ESRI types found here: "
                    "https://developers.arcgis.com/web-map-specification/objects/field/"
                )

        name_set = set(names) if names is not None else None
        type_set = (
            {types}
            if isinstance(types, str)
            else (set(types) if types is not None else None)
        )

        result = self.fields
        if name_set is not None:
            result = [f for f in result if f["name"] in name_set]
        if type_set is not None:
            result = [f for f in result if f.get("type") in type_set]
        if editable is not None:
            result = [f for f in result if f.get("editable", False) == editable]
        if nullable is not None:
            result = [f for f in result if f.get("nullable", True) == nullable]

        return FieldsResult(fields=result)

    def to_frame(self) -> pd.DataFrame:
        """Return field definitions as a DataFrame (one row per field)."""
        return pd.DataFrame(self.fields)

    def _resolve_names(
        self, names: Iterable[str], *, ignore_case: bool = False
    ) -> list[str]:
        """Check that every name is one of these fields.

        Args:
            names: Field names to check.
            ignore_case: Whether a name can differ in case from its field's.

        Returns:
            The names in the order given, spelled as the fields are.

        Raises:
            InvalidParameterError: If any name isn't one of the fields. The
                message lists every unknown name and every valid one.
        """

        def key(name: str) -> str:
            """Return the form of *name* that is compared."""
            return name.lower() if ignore_case else name

        names = list(names)
        listed = {key(name): name for name in self.names}
        unknown = sorted({name for name in names if key(name) not in listed})
        if unknown:
            raise InvalidParameterError(
                f"Unknown field names: {', '.join(unknown)}. "
                f"Valid fields: {', '.join(sorted(self.names))}"
            )
        return [listed[key(name)] for name in names]
