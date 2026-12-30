"""ReverseGeocodeResult: the addresses found for points, one item per input row."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import Annotated, Self, get_args

import geopandas as gpd
import pandas as pd
from pydantic import Field, InstanceOf

from archibald.models._literals import ReverseGeocodeStatus, validate_literal_values
from archibald.models.reverse_geocode_item import ReverseGeocodeItem
from archibald.serializers._frames import add_points, item_frame, join_input
from archibald.serializers._geocode import attribute_filter


@dataclass(frozen=True)
class ReverseGeocodeResult:
    """The address at or near each of the points given.

    Built only by ``reverse_geocode()``, which keeps the input rows in
    ``_input`` for ``to_frame()``. They are left out of equality, repr and
    JSON.

    Attributes:
        items: One item per input row, in input order.
        crs: WKID or WKT of the items' locations, as the server reported it;
            None when no address was found.
    """

    items: tuple[ReverseGeocodeItem, ...]
    crs: int | str | None
    _input: Annotated[InstanceOf[pd.DataFrame], Field(exclude=True)] = field(
        compare=False, repr=False
    )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def has_failures(self) -> bool:
        """Whether any point's request failed.

        Only ``"failed"`` counts. The other statuses are answers, and sending
        those points again gives the same ones.
        """
        return any(item.status == "failed" for item in self.items)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def filter(
        self,
        *,
        statuses: ReverseGeocodeStatus | Collection[ReverseGeocodeStatus] | None = None,
        address_type: str | Sequence[str] | None = None,
        **attributes: object,
    ) -> Self:
        """Return the items that meet every criterion given.

        Only matched items have attributes, so *address_type* and
        *attributes* never keep the others.

        Args:
            statuses: One or more statuses to keep.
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
            InvalidParameterError: If a status is not a valid value.
            InvalidParameterError: If the locator returned no attribute by
                that name. Never raised when it found no address.
        """
        wanted_statuses = validate_literal_values(
            statuses, ReverseGeocodeStatus, "statuses"
        )
        if address_type is not None:
            attributes["Addr_type"] = address_type
        matches = attribute_filter(
            [item.attributes for item in self.items if item.status == "matched"],
            attributes,
        )
        return replace(
            self,
            items=tuple(
                item
                for item in self.items
                if (wanted_statuses is None or item.status in wanted_statuses)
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

        Metadata columns: ``position``, ``status`` (categorical),
        ``address``, ``x``, ``y`` and ``crs``; a column per attribute, named
        as the locator does; then each error dict flattened into
        ``error_<snake_case_key>`` columns. ``x`` and ``y`` are where the
        address is, not the input point. The ``X`` and ``Y`` attributes are
        the same place, but ignore ``out_sr``.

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
        dtypes = {
            "position": "int64",
            "status": pd.CategoricalDtype(list(get_args(ReverseGeocodeStatus))),
            "address": "string",
            "x": "float64",
            "y": "float64",
            "crs": "object",
        }
        return join_input(
            self._input,
            item_frame(self.items, dtypes),
            include_input=include_input,
            include_metadata=include_metadata,
            metadata_prefix=metadata_prefix,
        )

    def to_geodataframe(
        self, *, include_input: bool = True, metadata_prefix: str = "_geocode_"
    ) -> gpd.GeoDataFrame:
        """Return ``to_frame()``'s rows with the addresses' locations as geometry.

        Args:
            include_input: As in ``to_frame``.
            metadata_prefix: As in ``to_frame``.

        Returns:
            GeoDataFrame with ``to_frame()``'s columns and the points in
            ``crs``, None for an item without a location. Their column is
            ``geometry``, prefixed like the other metadata columns when
            beside the input rows. Input points stay in their own column.

        Raises:
            InvalidParameterError: For any reason ``to_frame`` raises.
        """
        frame = self.to_frame(
            include_input=include_input, metadata_prefix=metadata_prefix
        )
        name = f"{metadata_prefix}geometry" if include_input else "geometry"
        return add_points(frame, self.items, name=name, crs=self.crs)
