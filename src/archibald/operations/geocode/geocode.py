"""GeocodeOperation: find the best match for each of many addresses."""

from __future__ import annotations

import json
from dataclasses import replace
from itertools import batched
from typing import TYPE_CHECKING

import anyio

from archibald.errors import failure_error
from archibald.exceptions import InvalidParameterError, ServiceError
from archibald.models.geocode_result import GeocodeResult
from archibald.models.geocode_result_item import GeocodeResultItem
from archibald.operations.geocode.base import BaseGeocodeOperation
from archibald.serializers._addresses import addresses_to_frame
from archibald.serializers._geometry import convert_sr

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
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, params: GeocodeParams) -> GeocodeResult:
        """Check the addresses and options, then geocode them in batches.

        Args:
            params: The addresses and options, validated without metadata.

        Returns:
            One item per input row, in input order. A request that fails
            doesn't raise or stop the others: its rows become ``"failed"``
            items. Nothing is sent when every row is screened.

        Raises:
            InvalidParameterError: If an address names a field the locator
                doesn't have, or is a str and the locator has no one-line
                field.
            InvalidParameterError: If a provided category or out_field isn't
                one of the locator's, or batch_size is over its limit.
        """
        await self._validate_match_options(params)
        batches, rows, screened_items = await self._prepare_batches(params)
        options = self._build_match_options(params)
        if params.out_fields is not None and "Status" not in params.out_fields:
            options["outFields"] += ",Status"

        answers: list[GeocodeResultItem] = []

        async def run(batch: list[dict]) -> None:
            """Geocode one batch and keep its items."""
            answers.extend(await self._geocode_batch(batch, options, params))

        async with anyio.create_task_group() as tg:
            for batch in batches:
                tg.start_soon(run, batch)

        items = screened_items + [
            replace(answer, position=position)
            for answer in answers
            for position in rows[answer.position]
        ]
        return GeocodeResult(
            items=tuple(sorted(items, key=lambda item: item.position)),
            crs=next((a.crs for a in answers if a.status != "failed"), None),
            _input=addresses_to_frame(params.addresses),
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _geocode_batch(
        self, batch: list[dict], options: dict, params: GeocodeParams
    ) -> list[GeocodeResultItem]:
        """Send one batch and read the response.

        Args:
            batch: ESRI records, from ``_prepare_batches``.
            options: Form data to send with them. Its ``outFields`` must
                include ``Status``.
            params: The options as the caller gave them.

        Returns:
            One item per record, in order, with the record's ``OBJECTID`` as
            its position. Every item is ``"failed"`` when the request fails or
            its response can't be read; one is when the response leaves its
            record out.
        """
        positions = [record["attributes"]["OBJECTID"] for record in batch]
        found: dict[int, GeocodeResultItem] = {}
        failure: Exception = ServiceError(
            code=-1, message="The response has no result for this address."
        )
        try:
            response = await self._service._client.post(
                endpoint=self._endpoint,
                data={"addresses": json.dumps({"records": batch}), **options},
            )
            data = response.json()
            crs = convert_sr(data.get("spatialReference"), direction="from_esri")
            items = [
                GeocodeResultItem._from_esri(entry, crs, min_score=params.min_score)
                for entry in data["locations"]
            ]
            if params.out_fields is not None and "Status" not in params.out_fields:
                for item in items:
                    del item.attributes["Status"]
            found = {item.position: item for item in items}
        except Exception as exc:
            failure = exc

        error = failure_error(failure, outcome_unknown=False)
        return [
            found.get(position)
            or GeocodeResultItem(
                x=None,
                y=None,
                crs=None,
                position=position,
                status="failed",
                error=error,
            )
            for position in positions
        ]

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
