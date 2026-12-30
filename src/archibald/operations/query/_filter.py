"""QueryFilter: the row filter shared by every /query response mode."""

from __future__ import annotations

import re
from dataclasses import dataclass

from shapely.geometry.base import BaseGeometry

from archibald.exceptions import InvalidParameterError
from archibald.models._literals import (
    DistanceUnit,
    SpatialRel,
    validate_literal_values,
)
from archibald.serializers._geometry import (
    convert_sr,
    esri_geometry_type,
    parse_geometry,
)
from archibald.serializers._query import ESRI_DISTANCE_UNITS, ESRI_SPATIAL_RELS


@dataclass(frozen=True)
class QueryFilter:
    """Which rows a /query request matches, validated without layer metadata.

    Construction parses a str geometry into a dict and runs every check that
    needs no layer metadata. Checks against the layer (geometry type, field
    types) happen in the operation.

    Attributes:
        where: WHERE clause (default "1=1" matches all rows).
        geometry: Geometry filter: a shapely geometry or an ESRI JSON dict. A
            str of ESRI JSON or simple syntax (``x,y`` for a point,
            ``xmin,ymin,xmax,ymax`` for an envelope) is parsed into a dict.
        in_sr: WKID or WKT of geometry. Required for a shapely geometry. For a
            dict, pass in_sr or embed a spatialReference, not both.
        spatial_rel: Simple-name relationship each row must have with geometry.
        relation_param: 9-character DE-9IM pattern of T, F, *, 0, 1 or 2.
            Required when spatial_rel is "relation", and only then.
        distance: Buffer geometry by this distance (> 0). Requires units.
        units: Simple-name unit of distance. Requires distance.
    """

    where: str = "1=1"
    geometry: BaseGeometry | dict | str | None = None
    in_sr: int | str | None = None
    spatial_rel: SpatialRel | None = None
    relation_param: str | None = None
    distance: float | None = None
    units: DistanceUnit | None = None

    def __post_init__(self) -> None:
        """Parse a str geometry, then validate the filter without layer metadata.

        Raises:
            InvalidParameterError: If spatial_rel or units is an ESRI name
                rather than its simple name.
            InvalidParameterError: If in_sr, spatial_rel, relation_param,
                distance or units is given without a geometry.
            InvalidParameterError: If distance and units aren't given together.
            InvalidParameterError: If distance is not a number > 0.
            InvalidParameterError: If units is unknown.
            InvalidParameterError: If in_sr is not a WKID or WKT string.
            InvalidParameterError: If a str geometry is neither ESRI JSON nor
                simple syntax.
            InvalidParameterError: If geometry is not shapely, a dict or a str.
            InvalidParameterError: If a dict geometry is not valid ESRI JSON.
            InvalidParameterError: If a shapely geometry lacks in_sr.
            InvalidParameterError: If a shapely geometry is empty.
            InvalidParameterError: If a dict geometry has both an embedded
                spatialReference and in_sr.
            InvalidParameterError: If spatial_rel is unknown.
            InvalidParameterError: If spatial_rel is "relation" without
                relation_param.
            InvalidParameterError: If relation_param is given without
                spatial_rel="relation".
            InvalidParameterError: If relation_param isn't a 9-character DE-9IM
                pattern.
        """
        object.__setattr__(self, "geometry", parse_geometry(self.geometry))

        for name, value, esri_names in (
            ("spatial_rel", self.spatial_rel, ESRI_SPATIAL_RELS),
            ("units", self.units, ESRI_DISTANCE_UNITS),
        ):
            simple = next((k for k, v in esri_names.items() if v == value), None)
            if simple is not None:
                raise InvalidParameterError(
                    f"{name} takes simple names; did you mean {name}={simple!r} "
                    f"instead of {value!r}?"
                )

        if self.geometry is None:
            if any(
                p is not None
                for p in (
                    self.in_sr,
                    self.spatial_rel,
                    self.relation_param,
                    self.distance,
                    self.units,
                )
            ):
                raise InvalidParameterError(
                    "in_sr, spatial_rel, relation_param, distance and units "
                    "require a geometry."
                )
            return

        if (self.distance is None) != (self.units is None):
            raise InvalidParameterError("distance and units must be given together.")
        if self.distance is not None:
            if isinstance(self.distance, bool) or not isinstance(
                self.distance, (int, float)
            ):
                raise InvalidParameterError(
                    f"distance must be a number, got {type(self.distance).__name__}."
                )
            if not self.distance > 0:
                raise InvalidParameterError(
                    f"distance must be > 0, got {self.distance}."
                )
            validate_literal_values(self.units, DistanceUnit, "units")

        if self.in_sr is not None:
            convert_sr(self.in_sr, direction="to_esri")

        if isinstance(self.geometry, str):
            raise InvalidParameterError(
                "A str geometry must be ESRI JSON or simple syntax ('x,y' or "
                f"'xmin,ymin,xmax,ymax'), got {self.geometry!r}."
            )
        if not isinstance(self.geometry, (BaseGeometry, dict)):
            raise InvalidParameterError(
                "geometry must be a shapely geometry or an ESRI JSON dict or "
                f"str, got {type(self.geometry).__name__}."
            )
        esri_geometry_type(self.geometry)
        if isinstance(self.geometry, BaseGeometry):
            if self.in_sr is None:
                raise InvalidParameterError(
                    "A shapely geometry carries no spatial reference; pass in_sr."
                )
            if self.geometry.is_empty:
                raise InvalidParameterError("Query geometry must not be empty.")
        elif self.in_sr is not None and "spatialReference" in self.geometry:
            raise InvalidParameterError(
                "Pass either in_sr or a spatialReference embedded in the "
                "geometry, not both."
            )

        if self.spatial_rel is not None:
            validate_literal_values(self.spatial_rel, SpatialRel, "spatial_rel")

        if self.spatial_rel == "relation" and self.relation_param is None:
            raise InvalidParameterError(
                "spatial_rel='relation' requires relation_param."
            )
        if self.relation_param is not None:
            if self.spatial_rel != "relation":
                raise InvalidParameterError(
                    "relation_param has no effect unless spatial_rel='relation'."
                )
            if not isinstance(self.relation_param, str) or not re.fullmatch(
                r"[TF*012]{9}", self.relation_param
            ):
                raise InvalidParameterError(
                    "relation_param must be a 9-character DE-9IM pattern of "
                    "T, F, *, 0, 1 or 2 (e.g. 'T********'), got "
                    f"{self.relation_param!r}."
                )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def geometry_type(self) -> str | None:
        """ESRI ``geometryType`` of the geometry, or None without one."""
        if self.geometry is None:
            return None
        return esri_geometry_type(self.geometry)  # type: ignore[arg-type]
