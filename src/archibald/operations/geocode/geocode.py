"""GeocodeOperation: find the best match for each of many addresses."""

from __future__ import annotations

from itertools import batched
from typing import TYPE_CHECKING

from archibald.exceptions import InvalidParameterError
from archibald.models.geocode_result_item import GeocodeResultItem
from archibald.operations.geocode.base import BaseGeocodeOperation

if TYPE_CHECKING:
    from archibald.operations.geocode._params import GeocodeParams
    from archibald.services.geocode_service import GeocodeService


class GeocodeOperation(BaseGeocodeOperation):
    """Execute geocodeAddresses on a GeocodeService.

    Instantiated once at GeocodeService.__init__ time.
    """

    def __init__(self, service: GeocodeService) -> None:
        """Bind the operation to its service.

        Args:
            service: The locator whose geocodeAddresses endpoint this
                operation calls.
        """
        super().__init__(service)
        self._endpoint = f"{service._service_path}/geocodeAddresses"

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _prepare_batches(
        self, params: GeocodeParams
    ) -> tuple[list[list[dict]], dict[int, list[int]], list[GeocodeResultItem]]:
        """Turn the input rows into batches of records to send.

        Args:
            params: The addresses and options.

        Returns:
            Three values:

            - The batches, each a list of ESRI records. A record's
              ``OBJECTID`` is the position of its row. With ``dedupe``, only
              the first row with an address gets a record.
            - For each ``OBJECTID``, the positions of every row it answers
              for, its own first.
            - An item for each row that a screening rule holds back.

        Raises:
            InvalidParameterError: If an address names a field the locator
                doesn't have, or is a str and the locator has no one-line
                field.
            InvalidParameterError: If batch_size is over the locator's limit.
        """
        batch_size = await self._resolve_batch_size(params.batch_size)
        prepared = await self._prepare_addresses(params.normalized, params.screen or ())

        records: list[dict] = []
        rows: dict[int, list[int]] = {}
        screened_items: list[GeocodeResultItem] = []
        first_rows: dict[frozenset, int] = {}
        for position, (address, screened) in enumerate(prepared):
            if screened is not None:
                rule, reason = screened
                screened_items.append(
                    GeocodeResultItem(
                        x=None,
                        y=None,
                        crs=None,
                        position=position,
                        status="screened",
                        screen_rule=rule,
                        screen_reason=reason,
                    )
                )
                continue
            if params.dedupe:
                key = frozenset((name, text.lower()) for name, text in address.items())
                first = first_rows.setdefault(key, position)
                if first != position:
                    rows[first].append(position)
                    continue
            rows[position] = [position]
            records.append({"attributes": {"OBJECTID": position, **address}})

        batches = [list(batch) for batch in batched(records, batch_size)]
        return batches, rows, screened_items

    async def _resolve_batch_size(self, batch_size: int | None) -> int:
        """Choose how many addresses to send per request.

        Args:
            batch_size: The size asked for, or None to let the locator decide.

        Returns:
            *batch_size* when given. Otherwise the locator's suggested size,
            or its limit when it suggests none.

        Raises:
            InvalidParameterError: If batch_size is over the locator's limit.
                The server would drop the extra addresses without an error.
        """
        limit = await self._service.max_batch_size() or 0
        if batch_size is None:
            return min(await self._service.suggested_batch_size() or limit, limit)
        if batch_size > limit:
            raise InvalidParameterError(
                f"batch_size can't be more than {limit}, the limit of "
                f"{self._service._service_path}; got {batch_size}."
            )
        return batch_size
