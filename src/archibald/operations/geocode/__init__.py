"""Operations for a locator's geocoding endpoints, one module per service method."""

from archibald.operations.geocode._params import CandidatesParams, SuggestParams
from archibald.operations.geocode.candidates import CandidatesOperation
from archibald.operations.geocode.suggest import SuggestOperation

__all__ = [
    "CandidatesOperation",
    "CandidatesParams",
    "SuggestOperation",
    "SuggestParams",
]
