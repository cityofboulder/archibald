"""GeocodeResult: what a batch geocode found, one item per input row."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import Annotated, Self, get_args

import geopandas as gpd
import pandas as pd
from pydantic import Field, InstanceOf

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import (
    GeocodeStatus,
    ScreenRule,
    validate_literal_values,
)
from archibald.models.geocode_result_item import GeocodeResultItem
from archibald.serializers._frames import attach_metadata, error_frame
from archibald.serializers._geocode import attribute_filter


@dataclass(frozen=True)
class GeocodeResult:
    """The best match for each address in a batch.

    Built only by ``geocode()``, which keeps the input rows in ``_input`` for
    ``to_frame()``. They are left out of equality, repr and JSON.

    Attributes:
        items: One item per input row, in input order.
        crs: WKID or WKT of the items' locations, as the server reported it;
            None when no request succeeded.
    """

    items: tuple[GeocodeResultItem, ...]
    crs: int | str | None
    _input: Annotated[InstanceOf[pd.DataFrame], Field(exclude=True)] = field(
        compare=False, repr=False
    )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def has_failures(self) -> bool:
        """Whether any address's request failed.

        Only ``"failed"`` counts. The other statuses are answers, and sending
        those addresses again gives the same ones.
        """
        return any(item.status == "failed" for item in self.items)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def filter(
        self,
        *,
        statuses: GeocodeStatus | Collection[GeocodeStatus] | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
        screen_rules: ScreenRule | Collection[ScreenRule] | None = None,
        address_type: str | Sequence[str] | None = None,
        **attributes: object,
    ) -> Self:
        """Return the items that meet every criterion given.

        Screened and failed items have no attributes, so *address_type* and
        *attributes* never keep them.

        Args:
            statuses: One or more statuses to keep.
            min_score: The lowest score to keep. Items without a score are
                left out.
            max_score: The highest score to keep. Items without a score are
                left out.
            screen_rules: One or more rules; keeps the addresses they held
                back.
            address_type: One or more ``Addr_type`` values to keep, e.g.
                ``["PointAddress", "Subaddress"]``.
            **attributes: One or more values to keep, by attribute name. Names
                ignore case and underscores, so ``st_name`` finds ``StName``.
                Values must match exactly, including case, except that None
                finds missing ones, null or blank: ``city=["Boulder", None]``.

        Returns:
            A new result with the matching items, in the same order. They
            still map back to their input rows.

        Raises:
            InvalidParameterError: If a status or screening rule is not a
                valid value.
            InvalidParameterError: If the locator returned no attribute by
                that name. Never raised when it answered for no address.
        """
        wanted_statuses = validate_literal_values(statuses, GeocodeStatus, "statuses")
        wanted_rules = validate_literal_values(screen_rules, ScreenRule, "screen_rules")
        if address_type is not None:
            attributes["Addr_type"] = address_type
        matches = attribute_filter(
            [
                item.attributes
                for item in self.items
                if item.status not in ("screened", "failed")
            ],
            attributes,
        )
        return replace(
            self,
            items=tuple(
                item
                for item in self.items
                if (wanted_statuses is None or item.status in wanted_statuses)
                and (wanted_rules is None or item.screen_rule in wanted_rules)
                and (
                    min_score is None
                    or (item.score is not None and item.score >= min_score)
                )
                and (
                    max_score is None
                    or (item.score is not None and item.score <= max_score)
                )
                and matches(item.attributes)
            ),
        )

    def to_frame(
        self,
        *,
        include_input: bool = True,
        include_metadata: bool = True,
        metadata_prefix: str = "_geocode_",
    ) -> pd.DataFrame:
        """Return one row per item, beside its input row.

        Metadata columns: ``position``, ``status`` and ``screen_rule``
        (categoricals), ``screen_reason``, ``address``, ``score``, ``x``,
        ``y`` and ``crs``; a column per attribute, named as the locator does;
        then each error dict flattened into ``error_<snake_case_key>``
        columns. The ``X`` and ``Y`` attributes are not ``x`` and ``y``: they
        ignore ``out_sr``.

        Args:
            include_input: Include the input rows, with their original index.
            include_metadata: Include the metadata columns. Beside input rows
                they are prefixed with *metadata_prefix*, and ``position`` is
                left out.
            metadata_prefix: Prefix for the metadata columns; ignored without
                the input rows.

        Returns:
            The DataFrame described above, never a GeoDataFrame, even when
            the input was one.

        Raises:
            InvalidParameterError: If both *include_input* and
                *include_metadata* are False.
            InvalidParameterError: If the input already has a column named
                like a prefixed metadata column.
        """
        if not include_input:
            if not include_metadata:
                raise InvalidParameterError(
                    "include_input and include_metadata cannot both be False."
                )
            return self._metadata_frame()
        rows = pd.DataFrame(self._input.iloc[[i.position for i in self.items]])
        if not include_metadata:
            return rows
        metadata = self._metadata_frame().drop(columns="position")
        return attach_metadata(rows, metadata.add_prefix(metadata_prefix))

    def to_geodataframe(
        self, *, include_input: bool = True, metadata_prefix: str = "_geocode_"
    ) -> gpd.GeoDataFrame:
        """Return ``to_frame()``'s rows with the matched locations as geometry.

        Args:
            include_input: As in ``to_frame``.
            metadata_prefix: As in ``to_frame``.

        Returns:
            GeoDataFrame with ``to_frame()``'s columns and the points in
            ``crs``, None for an item without a location. Their column is
            ``geometry``, prefixed like the other metadata columns when
            beside the input rows.

        Raises:
            InvalidParameterError: For any reason ``to_frame`` raises.
        """
        frame = self.to_frame(
            include_input=include_input, metadata_prefix=metadata_prefix
        )
        name = f"{metadata_prefix}geometry" if include_input else "geometry"
        points = [None if item.x is None else item.to_shapely() for item in self.items]
        frame = attach_metadata(frame, pd.DataFrame({name: points}, dtype=object))
        return gpd.GeoDataFrame(frame, geometry=name, crs=self.crs)

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    def _metadata_frame(self) -> pd.DataFrame:
        """Return the metadata columns ``to_frame`` describes, unprefixed."""
        dtypes = {
            "position": "int64",
            "status": pd.CategoricalDtype(list(get_args(GeocodeStatus))),
            "screen_rule": pd.CategoricalDtype(list(get_args(ScreenRule))),
            "screen_reason": "string",
            "address": "string",
            "score": "float64",
            "x": "float64",
            "y": "float64",
            "crs": "object",
        }
        core = pd.DataFrame(
            [[getattr(item, name) for name in dtypes] for item in self.items],
            columns=list(dtypes),
            dtype=object,
        ).astype(dtypes)
        attributes = pd.DataFrame(
            [item.attributes for item in self.items], index=core.index
        ).convert_dtypes()
        errors = error_frame([item.error for item in self.items])
        return pd.concat([core, attributes, errors], axis=1)
