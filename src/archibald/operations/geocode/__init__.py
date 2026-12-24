"""Operations for a locator's geocoding endpoints, one module per service method."""

from archibald.operations.geocode._params import SuggestParams
from archibald.operations.geocode.suggest import SuggestOperation

__all__ = ["SuggestOperation", "SuggestParams"]
