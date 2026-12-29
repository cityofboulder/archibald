"""Operations for a locator's geocoding endpoints, one module per service method."""

from archibald.operations.geocode._params import (
    CandidatesParams,
    GeocodeParams,
    ReverseGeocodeParams,
    SuggestParams,
)
from archibald.operations.geocode.candidates import CandidatesOperation
from archibald.operations.geocode.geocode import GeocodeOperation
from archibald.operations.geocode.reverse import ReverseGeocodeOperation
from archibald.operations.geocode.suggest import SuggestOperation

__all__ = [
    "CandidatesOperation",
    "CandidatesParams",
    "GeocodeOperation",
    "GeocodeParams",
    "ReverseGeocodeOperation",
    "ReverseGeocodeParams",
    "SuggestOperation",
    "SuggestParams",
]
