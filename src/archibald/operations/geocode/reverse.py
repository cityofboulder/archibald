"""ReverseGeocodeOperation: find the address at or near each of many points."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

import anyio

from archibald.errors import failure_error
from archibald.exceptions import AddressNotFoundError
from archibald.models.fields_result import FieldsResult
from archibald.models.reverse_geocode_item import ReverseGeocodeItem
from archibald.models.reverse_geocode_result import ReverseGeocodeResult
from archibald.operations.geocode.base import BaseGeocodeOperation
from archibald.serializers._geocode import ESRI_FEATURE_TYPES, ESRI_PREFERRED_LABELS

if TYPE_CHECKING:
    from archibald.operations.geocode._params import ReverseGeocodeParams
    from archibald.services.geocode_service import GeocodeService


class ReverseGeocodeOperation(BaseGeocodeOperation):
    """Execute reverseGeocode on a GeocodeService.

    Instantiated once at GeocodeService.__init__ time.
    """

    def __init__(self, service: GeocodeService) -> None:
        """Bind the operation to its service.

        Args:
            service: The locator whose reverseGeocode endpoint this operation
                calls.
        """
        super().__init__(service)
        self._endpoint = f"{service._service_path}/reverseGeocode"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(self, params: ReverseGeocodeParams) -> ReverseGeocodeResult:
        """Check the output fields, then look up each point in its own request.

        Args:
            params: The points and options, validated without metadata.

        Returns:
            One item per input row, in input order. A request that fails
            doesn't raise or stop the others: its rows become ``"failed"``
            items. Nothing is sent when every point is missing.

        Raises:
            InvalidParameterError: If a provided out_field isn't one of the
                locator's.
        """
        if params.out_fields is not None:
            await self._validate_out_fields(params.out_fields)
        options = self._build_options(params)
        requests, items = self._prepare_requests(params)
        await self._warn_credits(len(requests), kind="point")

        async def run(location: str, positions: list[int]) -> None:
            """Look up one point, and copy its item to each row that has it."""
            item = await self._find_address(location, positions[0], options, params)
            items.extend(replace(item, position=position) for position in positions)

        async with anyio.create_task_group() as tg:
            for location, positions in requests:
                tg.start_soon(run, location, positions)

        items.sort(key=lambda item: item.position)
        return ReverseGeocodeResult(
            items=tuple(items),
            crs=next((item.crs for item in items if item.crs is not None), None),
            _input=params.frame,
        )

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @staticmethod
    def _build_options(params: ReverseGeocodeParams) -> dict:
        """Convert the options in *params* to ESRI's form data conventions.

        Args:
            params: The options to convert.

        Returns:
            Form data to send with every point. Options that are None are left
            out, and so is ``forStorage`` when False. ``outFields`` becomes
            ``"*"`` when None, and otherwise always includes ``Match_addr``,
            which items are read from.
        """
        out_fields = ",".join(params.out_fields or ("*",))
        if params.out_fields is not None and "Match_addr" not in params.out_fields:
            out_fields += ",Match_addr"
        data = {
            "outFields": out_fields,
            "outSR": params.out_sr,
            "featureTypes": params.feature_types
            and ",".join(ESRI_FEATURE_TYPES[name] for name in params.feature_types),
            "locationType": params.location_type,
            "preferredLabelValues": params.preferred_label_values
            and ",".join(
                ESRI_PREFERRED_LABELS[label] for label in params.preferred_label_values
            ),
            "langCode": params.lang_code,
            "forStorage": "true" if params.for_storage else None,
        }
        return {key: value for key, value in data.items() if value is not None}

    @staticmethod
    def _prepare_requests(
        params: ReverseGeocodeParams,
    ) -> tuple[list[tuple[str, list[int]]], list[ReverseGeocodeItem]]:
        """Decide which points to send, and which rows each one answers for.

        Args:
            params: The points, and whether to dedupe them.

        Returns:
            Two values:

            - Each point to send, as ESRI JSON text, with the positions of its
              rows. With ``dedupe``, identical points share one entry.
            - A ``"screened"`` item for each missing point.
        """
        requests: list[tuple[str, list[int]]] = []
        screened: list[ReverseGeocodeItem] = []
        rows: dict[str, list[int]] = {}
        for position, point in enumerate(params.normalized):
            if point is None:
                screened.append(
                    ReverseGeocodeItem(
                        x=None, y=None, crs=None, position=position, status="screened"
                    )
                )
                continue
            location = json.dumps(point)
            if params.dedupe and location in rows:
                rows[location].append(position)
                continue
            rows[location] = [position]
            requests.append((location, rows[location]))
        return requests, screened

    async def _find_address(
        self,
        location: str,
        position: int,
        options: dict,
        params: ReverseGeocodeParams,
    ) -> ReverseGeocodeItem:
        """Send one point and read the response.

        Args:
            location: The point, as ESRI JSON text.
            position: Row position of the point; its first, if it repeats.
            options: Form data to send with it, from ``_build_options``.
            params: The options as the caller gave them.

        Returns:
            The item for that row: ``"matched"``; ``"unmatched"`` when the
            locator finds no address; or ``"failed"`` when the request fails
            or its response can't be read.
        """
        try:
            response = await self._service._client.post(
                endpoint=self._endpoint, data={"location": location, **options}
            )
            item = ReverseGeocodeItem._from_esri(response.json(), position=position)
        except AddressNotFoundError:
            return ReverseGeocodeItem(
                x=None, y=None, crs=None, position=position, status="unmatched"
            )
        except Exception as exc:
            return ReverseGeocodeItem(
                x=None,
                y=None,
                crs=None,
                position=position,
                status="failed",
                error=failure_error(exc, outcome_unknown=False),
            )
        if params.out_fields is not None and "Match_addr" not in params.out_fields:
            del item.attributes["Match_addr"]
        return item

    async def _validate_out_fields(self, out_fields: Sequence[str]) -> None:
        """Check output fields against everything reverseGeocode can return.

        That is the locator's candidate and address fields, plus ``InputX``
        and ``InputY``, which its metadata doesn't list.

        Args:
            out_fields: Names to check.

        Raises:
            InvalidParameterError: If a name isn't one of them.
        """
        listed = [
            *(await self._service.candidate_fields()).names,
            *(await self._service.address_fields()).names,
            "InputX",
            "InputY",
        ]
        fields = FieldsResult(fields=[{"name": name} for name in dict.fromkeys(listed)])
        fields._resolve_names(out_fields)
