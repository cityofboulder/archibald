"""CandidatesResult: the possible matches a locator found for an address."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Self

import geopandas as gpd
import pandas as pd

from archibald.exceptions import InvalidParameterError
from archibald.models.address_candidate import AddressCandidate
from archibald.serializers._geometry import convert_sr


@dataclass(frozen=True)
class CandidatesResult:
    """The candidates a locator returned for one address.

    Attributes:
        candidates: The candidates, in the locator's order, which is usually
            best score first; empty when nothing matches.
        crs: WKID or WKT of the candidates' locations, as the server
            reported it.
    """

    candidates: tuple[AddressCandidate, ...]
    crs: int | str | None

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def filter(
        self,
        *,
        address_type: str | Sequence[str] | None = None,
        **attributes: object,
    ) -> Self:
        """Return the candidates whose attributes match every value given.

        Args:
            address_type: One or more ``Addr_type`` values to keep, e.g.
                ``["PointAddress", "Subaddress"]``.
            **attributes: One or more values to keep, by attribute name. Names
                ignore case and underscores, so ``st_name`` finds ``StName``.
                Values must match exactly, including case. None keeps every
                value.

        Returns:
            A new result with the matching candidates, in the same order.

        Raises:
            InvalidParameterError: If no candidate has an attribute by that
                name. Never raised when there are no candidates.
        """

        def simplify(name: str) -> str:
            """Return *name* without case and underscores."""
            return name.replace("_", "").lower()

        if not self.candidates:
            return self

        names = {
            simplify(name): name
            for candidate in self.candidates
            for name in candidate.attributes
        }
        criteria = list(attributes.items())
        if address_type is not None:
            criteria.append(("Addr_type", address_type))
        unknown = [name for name, _ in criteria if simplify(name) not in names]
        if unknown:
            raise InvalidParameterError(
                f"No candidate has the attribute(s) {', '.join(map(repr, unknown))}. "
                f"Available: {', '.join(names.values()) or 'none'}. Attributes left "
                "out of out_fields aren't returned."
            )

        wanted = {
            names[simplify(name)]: list(value)
            if isinstance(value, (list, tuple, set, frozenset))
            else [value]
            for name, value in criteria
            if value is not None
        }
        return replace(
            self,
            candidates=tuple(
                candidate
                for candidate in self.candidates
                if all(
                    candidate.attributes.get(name) in values
                    for name, values in wanted.items()
                )
            ),
        )

    def to_frame(self) -> pd.DataFrame:
        """Return the candidates as a pandas DataFrame.

        Returns:
            DataFrame with one row per candidate, in the locator's order:
            ``address``, ``score``, ``x`` and ``y``, then a column per
            attribute, named as the locator does. The ``X`` and ``Y``
            attributes are not ``x`` and ``y``: they ignore ``out_sr``.
            Without candidates, only the first four columns.
        """
        columns = ["address", "score", "x", "y"]
        if not self.candidates:
            return pd.DataFrame(columns=columns)
        return pd.DataFrame(
            [
                {name: getattr(candidate, name) for name in columns}
                | candidate.attributes
                for candidate in self.candidates
            ]
        )

    def to_geodataframe(self) -> gpd.GeoDataFrame:
        """Return the candidates as a geopandas GeoDataFrame.

        Returns:
            GeoDataFrame with ``to_frame()``'s columns and a point
            ``geometry`` in ``crs``, None for a candidate without a location.
        """
        points = [
            None if candidate.x is None else candidate.to_shapely()
            for candidate in self.candidates
        ]
        return gpd.GeoDataFrame(
            self.to_frame(),
            geometry=gpd.GeoSeries(pd.Series(points, dtype=object), crs=self.crs),
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, data: dict) -> Self:
        """Parse a findAddressCandidates response.

        Args:
            data: The response, ``{spatialReference, candidates}``.
        """
        crs = convert_sr(data.get("spatialReference"), direction="from_esri")
        return cls(
            candidates=tuple(
                AddressCandidate._from_esri(entry, crs) for entry in data["candidates"]
            ),
            crs=crs,
        )
