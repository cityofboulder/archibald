"""Query modes smoke-test script — checks count/ids/extent/distinct/statistics on a real layer.

Read-only. Ground truth comes from a raw ``returnCountOnly`` request and from
``layer.query()`` over the match set, summarized with pandas.

1. ``count()`` equals ``len(ids())`` equals the raw ``returnCountOnly``.
2. ``ids()`` is ascending with no duplicates and equals the queried OBJECTIDs.
3. ``count()`` is 0 and ``ids()`` is empty for ``where="1=0"``.
4. ``extent()`` contains every queried geometry, and its ``count`` equals
   either the number of non-null geometries (ArcGIS Enterprise) or every
   matching row (ArcGIS Online). Skipped on tables.
5. ``extent()`` is empty for ``where="1=0"`` (skipped on tables).
6. ``distinct(--group-field)`` equals the field's unique queried values.
7. Ungrouped ``statistics()`` count/sum/min/max/avg match pandas.
8. ``statistics()`` grouped by ``--group-field`` matches a pandas groupby.
9. Percentiles (continuous, discrete, discrete desc, and ``median``) match
   their SQL definitions over the queried values. Skipped when the layer
   doesn't advertise ``supportsPercentileStatistics``.

Every check queries the full match set; use ``--where`` to keep it modest. On
ArcGIS Enterprise, checks 6 and 8 raise ``TruncatedResponseError`` when there are
more groups than maxRecordCount, so pick a low-cardinality ``--group-field``.

FeatureServer and MapServer paths both work; the layer class follows the path.

Usage:
    uv run python scripts/smoke_test_query_modes.py \\
        --base-url https://gis.example.gov/ags/rest/services/ \\
        --service-path IT/SAMPS/FeatureServer \\
        --numeric-field POPULATION \\
        --group-field STATUS

    # Authenticated, with a narrower match set:
    uv run python scripts/smoke_test_query_modes.py \\
        --base-url https://gis.example.gov/ags/rest/services/ \\
        --service-path IT/SAMPS/MapServer \\
        --numeric-field POPULATION \\
        --group-field STATUS \\
        --where "OBJECTID < 5000" \\
        --username py_automation \\
        --password secret \\
        --portal-url https://gis.example.gov/portal
"""

import argparse
import math
import sys

import anyio
import pandas as pd

from archibald.auth import NoAuth, PortalTokenAuth
from archibald.client import ArchieClient
from archibald.services import FeatureLayer, MapLayer

_SEP = "-" * 60


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Query modes smoke test: count, ids, extent, distinct, statistics."
    )
    parser.add_argument(
        "--portal-url",
        default="https://www.arcgis.com",
        help="Portal URL for token generation. Defaults to ArcGIS Online.",
    )
    parser.add_argument(
        "--base-url", required=True, help="Base URL of the ArcGIS REST services root."
    )
    parser.add_argument(
        "--service-path",
        required=True,
        help="Path to the FeatureServer or MapServer, relative to --base-url.",
    )
    parser.add_argument(
        "--username",
        default=None,
        help="ArcGIS portal username. Omit for public/unauthenticated services.",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="ArcGIS portal password. Omit for public/unauthenticated services.",
    )
    parser.add_argument(
        "--layer-id",
        type=int,
        default=0,
        help="Layer index within the service. Defaults to 0.",
    )
    parser.add_argument(
        "--where",
        default="1=1",
        help="WHERE clause defining the match set. Defaults to '1=1'.",
    )
    parser.add_argument(
        "--numeric-field",
        required=True,
        help="Numeric field for sum/avg/min/max and percentiles.",
    )
    parser.add_argument(
        "--group-field",
        required=True,
        help="Low-cardinality field for distinct() and grouped statistics.",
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


def _skip(reason: str) -> None:
    """Print the SKIP line for a check that doesn't apply to this layer."""
    print(f"  => SKIP ({reason})")


def _close(actual: object, expected: object) -> bool:
    """Compare two values, with a float tolerance for numbers.

    ArcGIS Enterprise rounds avg, stddev and var to 6 decimal places, so the
    tolerance allows for that.
    """
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
    return actual == expected


def _compare_values(actual: dict, expected: dict) -> bool:
    """Print each named value side by side and whether all of them match."""
    ok = True
    for name, value in expected.items():
        match = _close(actual.get(name), value)
        ok &= match
        print(f"  {name:<12} expected {value!r:<24} got {actual.get(name)!r}")
    return _report(ok)


def _key(value: object) -> object:
    """Normalize a pandas missing value to None so group keys compare."""
    return None if pd.isna(value) else value


def _percentile_disc(values: list, p: float, descending: bool = False) -> object:
    """PERCENTILE_DISC: the first value whose cumulative share reaches p."""
    ordered = sorted(values, reverse=descending)
    return ordered[max(math.ceil(p * len(ordered)) - 1, 0)]


async def _raw_count(layer: FeatureLayer | MapLayer, where: str) -> int:
    """Send one returnCountOnly request directly, bypassing archibald."""
    response = await layer._client.post(
        endpoint=f"{layer._layer_path}/query",
        data={"where": where, "returnCountOnly": "true", "f": "json"},
    )
    return response.json().get("count", 0)


async def main(args: argparse.Namespace) -> None:
    """Run the query mode checks and report the outcome."""
    if args.username and args.password:
        auth = PortalTokenAuth(
            username=args.username, password=args.password, portal_url=args.portal_url
        )
    else:
        auth = NoAuth()

    layer_cls = (
        MapLayer
        if args.service_path.rstrip("/").endswith("MapServer")
        else FeatureLayer
    )
    num, group = args.numeric_field, args.group_field
    results: list[bool] = []

    async with ArchieClient(base_url=args.base_url, auth=auth) as client:
        layer = layer_cls(
            client=client, service_path=args.service_path, layer_id=args.layer_id
        )

        # --- Layer and ground truth ---
        _section("LAYER")
        oid = await layer.objectid_field()
        geometry_type = await layer.geometry_type()
        print(f"  layer class        : {layer_cls.__name__}")
        print(f"  objectid field     : {oid}")
        print(f"  geometry type      : {geometry_type}")
        print(f"  maxRecordCount     : {await layer.max_record_count()}")
        capabilities = await layer.query_capabilities()
        print(f"  percentiles        : {capabilities.percentile_statistics}")

        truth = (
            await layer.query(
                args.where,
                out_fields=list(dict.fromkeys([oid, num, group])),
                return_geometry=False,
            )
        ).to_frame()
        raw_count = await _raw_count(layer, args.where)
        print(f"  matching rows      : {raw_count} (query() gave {len(truth)})")
        if len(truth) != raw_count:
            raise SystemExit("ABORT: query() and returnCountOnly disagree.")
        if raw_count == 0:
            raise SystemExit("ABORT: No rows match --where.")

        # --- Count and IDs ---
        _section("1. count() == len(ids()) == raw returnCountOnly")
        n = await layer.count(args.where)
        oids = await layer.ids(args.where)
        print(f"  count()={n}  len(ids())={len(oids)}  raw={raw_count}")
        results.append(_report(n == len(oids) == raw_count))

        _section("2. ids() ascending, unique, equal to the queried OBJECTIDs")
        expected_oids = sorted(truth[oid].tolist())
        print(f"  first ids: {oids[:5]}")
        results.append(_report(oids == expected_oids))

        _section("3. count() and ids() empty for where='1=0'")
        n_empty, oids_empty = await layer.count("1=0"), await layer.ids("1=0")
        print(f"  count()={n_empty}  ids()={oids_empty}")
        results.append(_report(n_empty == 0 and oids_empty == []))

        # --- Extent ---
        _section("4. extent() contains every geometry; count is geometries or rows")
        if geometry_type is None:
            _skip("table")
        else:
            ext = await layer.extent(args.where, out_sr=4326)
            gdf = (
                await layer.query(args.where, out_fields=[oid], out_sr=4326)
            ).to_geodataframe()
            geoms = gdf.geometry[gdf.geometry.notna() & ~gdf.geometry.is_empty]
            xmin, ymin, xmax, ymax = geoms.total_bounds
            tol = 1e-6
            print(f"  extent   : {ext.xmin}, {ext.ymin}, {ext.xmax}, {ext.ymax}")
            print(f"  features : {xmin}, {ymin}, {xmax}, {ymax}")
            print(
                f"  count    : extent={ext.count}  non-null geometries={len(geoms)}"
                f"  rows={raw_count}"
            )
            if ext.count != len(geoms):
                print("  note     : count includes features without geometry")
            results.append(
                _report(
                    ext.xmin is not None
                    and ext.xmin <= xmin + tol
                    and ext.ymin <= ymin + tol
                    and ext.xmax >= xmax - tol
                    and ext.ymax >= ymax - tol
                    and ext.count in (len(geoms), raw_count)
                )
            )

        _section("5. extent() empty for where='1=0'")
        if geometry_type is None:
            _skip("table")
        else:
            ext = await layer.extent("1=0")
            print(
                f"  bounds={ext.xmin, ext.ymin, ext.xmax, ext.ymax}  count={ext.count}"
            )
            results.append(
                _report(
                    (ext.xmin, ext.ymin, ext.xmax, ext.ymax) == (None,) * 4
                    and ext.count == 0
                )
            )

        # --- Distinct ---
        _section(f"6. distinct({group!r}) == unique queried values")
        actual = {
            _key(v)
            for v in (await layer.distinct(group, where=args.where)).to_frame()[group]
        }
        expected = {_key(v) for v in truth[group]}
        print(f"  expected {len(expected)} values, got {len(actual)}")
        results.append(_report(actual == expected))

        # --- Statistics ---
        _section("7. statistics() ungrouped vs pandas")
        stats = (
            await layer.statistics(
                {
                    "n": (oid, "count"),
                    "total": (num, "sum"),
                    "lo": (num, "min"),
                    "hi": (num, "max"),
                    "mean": (num, "mean"),
                },
                where=args.where,
            )
        ).rows[0]
        values = truth[num].dropna()
        results.append(
            _compare_values(
                stats,
                {
                    "n": len(truth),
                    "total": float(values.sum()),
                    "lo": float(values.min()),
                    "hi": float(values.max()),
                    "mean": float(values.mean()),
                },
            )
        )

        _section(f"8. statistics() grouped by {group!r} vs pandas groupby")
        rows = (
            await layer.statistics(
                {"n": (oid, "count"), "total": (num, "sum")},
                where=args.where,
                group_by=group,
            )
        ).rows
        actual = {_key(r[group]): (r["n"], r["total"] or 0) for r in rows}
        grouped = truth.groupby(group, dropna=False)
        expected = {_key(k): (len(g), float(g[num].sum())) for k, g in grouped}
        mismatched = [
            k
            for k in expected.keys() | actual.keys()
            if k not in actual
            or k not in expected
            or actual[k][0] != expected[k][0]
            or not _close(actual[k][1], expected[k][1])
        ]
        print(f"  expected {len(expected)} groups, got {len(actual)}")
        if mismatched:
            print(f"  mismatched groups: {mismatched[:5]}")
        results.append(_report(not mismatched))

        _section("9. percentiles vs their SQL definitions")
        if not capabilities.percentile_statistics:
            _skip("layer doesn't advertise supportsPercentileStatistics")
        else:
            stats = (
                await layer.statistics(
                    {
                        "c90": (num, "percentile_continuous", 0.9),
                        "d90": (num, "percentile_discrete", 0.9),
                        "d90_desc": (num, "percentile_discrete", 0.9, "desc"),
                        "median": (num, "median"),
                    },
                    where=args.where,
                )
            ).rows[0]
            ordered = values.tolist()
            print(f"  {len(ordered)} non-null values")
            results.append(
                _compare_values(
                    stats,
                    {
                        "c90": float(values.quantile(0.9, interpolation="linear")),
                        "d90": _percentile_disc(ordered, 0.9),
                        "d90_desc": _percentile_disc(ordered, 0.9, descending=True),
                        "median": _percentile_disc(ordered, 0.5),
                    },
                )
            )

        # --- Summary ---
        _section("SUMMARY")
        passed = sum(results)
        print(f"  {passed}/{len(results)} checks passed")
        if all(results):
            print("  PASSED — every query mode matches its ground truth.")
        else:
            print("  FAILED — one or more checks did not match (see above).")

    if not all(results):
        sys.exit(1)


if __name__ == "__main__":
    anyio.run(main, parse_args())
