"""Geocoding smoke-test script — runs all four GeocodeService methods on a locator.

Read-only, and anonymous. ``--url`` picks the locator, the City of
Boulder's by default.

1. The locator advertises every method.
2. ``suggest()`` completes the start of the address, and ``find_candidates()``
   finds the suggestion picked by its ``magic_key``.
3. ``find_candidates()`` finds the address, best score first.
4. ``geocode()`` on a DataFrame matches the address, copies the answer to a row
   that repeats it, screens a blank row, and finds nothing for a nonsense one.
5. ``reverse_geocode()`` on the location from check 4 gives the same address.
6. ``reverse_geocode()`` on a point far from any address is ``unmatched``, not
   an error.

Can't spend ArcGIS Online credits: given Esri's World geocoder, it stops at the
first request that may cost any.

Usage:
    uv run python scripts/smoke_test_geocode.py

    # Another locator, with an address it knows and a lon,lat it has no address
    # within 100 meters of:
    uv run python scripts/smoke_test_geocode.py \\
        --url https://host/arcgis/rest/services/City/GeocodeServer \\
        --address "1 Main St, Springfield" --empty-point=-105.2255,40.0750
"""

import argparse
import sys
import warnings

import anyio
import pandas as pd

import archibald as arc

_SEP = "-" * 60


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Geocoding smoke test: all four methods on one locator."
    )
    parser.add_argument(
        "--url",
        default=(
            "https://gis.bouldercolorado.gov/ags_svr1/rest/services/locators/"
            "City_Of_Boulder_Address_Locator/GeocodeServer"
        ),
        help="The locator's GeocodeServer URL. Defaults to the City of Boulder's.",
    )
    parser.add_argument(
        "--address",
        default="1777 Broadway, Boulder, CO 80302",
        help="An address the locator matches, on one line.",
    )
    parser.add_argument(
        "--empty-point",
        default="-105.2255,40.0750",
        help="A lon,lat with no address nearby. Defaults to Boulder Reservoir.",
    )
    return parser.parse_args()


def _section(title: str) -> None:
    """Print a section header."""
    print()
    print(_SEP)
    print(f"  {title}")
    print(_SEP)


def _report(passed: bool) -> bool:
    """Print the PASS/FAIL line for a check and return ``passed``."""
    print(f"  => {'PASS' if passed else 'FAIL'}")
    return passed


async def _check_suggest(locator: arc.GeocodeService, address: str) -> bool:
    """Check 2: suggest from half the address, then find the first suggestion."""
    found = await locator.suggest(address[: len(address) // 2])
    print(f"  suggestions: {[s.text for s in found.suggestions]}")
    if not found.suggestions:
        return _report(False)
    choice = found.suggestions[0]
    result = await locator.find_candidates(choice.text, magic_key=choice.magic_key)
    print(f"  {choice.text!r} -> {[c.address for c in result.candidates]}")
    return _report(bool(result.candidates))


async def _check_find(locator: arc.GeocodeService, address: str) -> bool:
    """Check 3: find the address, best score first."""
    result = await locator.find_candidates(address)
    scores = [candidate.score for candidate in result.candidates]
    for candidate in result.candidates[:5]:
        print(f"  {candidate.score:6.2f} {candidate.address_type} {candidate.address}")
    return _report(bool(scores) and scores[0] == max(scores))


async def _check_batch(
    locator: arc.GeocodeService, address: str
) -> tuple[bool, arc.GeocodeResultItem]:
    """Check 4: geocode a DataFrame; also returns the item for the address."""
    rows = pd.DataFrame(
        {
            "case": ["address", "repeat", "blank", "nonsense"],
            "site": [address, f"  {address.upper()}", None, "zzqx qqzzv"],
        },
        index=[10, 20, 30, 40],
    )
    result = await locator.geocode(rows, address_column="site", out_sr=4326)
    frame = result.to_geodataframe()
    print(frame[["case", "_geocode_status", "_geocode_address", "_geocode_score"]])
    first, repeat, blank, nonsense = result.items
    passed = (
        first.status in ("matched", "tied")
        and (repeat.status, repeat.address) == (first.status, first.address)
        and (blank.status, blank.screen_rule) == ("screened", "empty")
        and nonsense.status == "unmatched"
        and list(frame.index) == list(rows.index)
        and not result.has_failures
    )
    return _report(passed), first


async def _check_round_trip(
    locator: arc.GeocodeService, item: arc.GeocodeResultItem
) -> bool:
    """Check 5: the location found for an address leads back to it."""
    if item.x is None:
        print("  no location from check 4 to look up")
        return _report(False)
    result = await locator.reverse_geocode(item.to_shapely(), in_sr=item.crs)
    [back] = result.items
    print(f"  {item.address!r} -> ({item.x:.6f}, {item.y:.6f}) -> {back.address!r}")
    return _report(back.address == item.address)


async def _check_miss(locator: arc.GeocodeService, point: str) -> bool:
    """Check 6: a point far from any address."""
    result = await locator.reverse_geocode(point, in_sr=4326)
    [item] = result.items
    print(f"  {point} -> {item.status} {item.address or ''} {item.error or ''}")
    return _report(item.status == "unmatched")


async def main(args: argparse.Namespace) -> None:
    """Run the geocoding checks and report the outcome."""
    warnings.filterwarnings("error", message="This may use ArcGIS Online credits")
    results: list[bool] = []

    async with arc.Client() as client:
        locator = arc.GeocodeService.from_url(client, args.url)

        _section("1. CAPABILITIES")
        capabilities = await locator.geocode_capabilities()
        print(f"  {args.url}\n  {capabilities}")
        results.append(
            _report(
                capabilities.suggest
                and capabilities.geocode
                and capabilities.batch_geocode
                and capabilities.reverse_geocode
            )
        )

        _section("2. SUGGEST, THEN FIND BY MAGIC KEY")
        results.append(await _check_suggest(locator, args.address))

        _section(f"3. find_candidates({args.address!r})")
        results.append(await _check_find(locator, args.address))

        _section("4. geocode() A DATAFRAME")
        passed, item = await _check_batch(locator, args.address)
        results.append(passed)

        _section("5. reverse_geocode() THE LOCATION FOUND")
        results.append(await _check_round_trip(locator, item))

        _section("6. reverse_geocode() FAR FROM ANY ADDRESS")
        results.append(await _check_miss(locator, args.empty_point))

    _section("RESULT")
    if all(results):
        print(f"  PASSED — all {len(results)} checks.")
    else:
        print(
            f"  FAILED — {results.count(False)} of {len(results)} checks (see above)."
        )
        sys.exit(1)


if __name__ == "__main__":
    try:
        anyio.run(main, parse_args())
    except UserWarning as exc:
        sys.exit(f"ABORT: nothing was spent. {exc}")
