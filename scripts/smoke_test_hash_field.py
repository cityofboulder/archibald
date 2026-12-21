"""hash_field smoke-test script: upsert(hash_field=...) and sync(hash_field=...) on a live editable layer.

Writes a few rows with reserved keys, then checks each hash rule with real requests:

  A. validation: bad hash_field values raise InvalidParameterError before any query or edit
  B. first upsert adds every row, and stores each hash
  C. the same frame again sends no applyEdits; the unchanged recipe equals len(df)
  D. a changed hash updates only that row, and stores the new hash
  E. a null hash on the layer is backfilled by the next upsert
  F. a null hash in df updates every run (null in df, then null on both sides)
  G. an integer hash equals the same digits stored as a string
  H. a new row is added beside unchanged ones
  I. (only with --sync) sync with hash_field deletes a removed row and skips unchanged ones

The layer needs an editable String hash field and an Integer or String key field. Integer keys
start at --key-base (default 990000); String keys are "archie-hash-smoke-<n>". The script stops
before writing if any of its keys already exist. Every row it adds is deleted at the end, even on
failure, and the leftover count is printed.

--sync runs sync(), which deletes every feature missing from the frame, so it refuses unless the
layer holds only this script's rows.

Usage:
    uv run python scripts/smoke_test_hash_field.py <layer-url> --key-field <name>
        --hash-field <name> [--key-base N] [--anonymous] [--sync]

The layer URL may come from ARCHIE_PROBE_LAYER_URL instead. --anonymous sends no token (for a
publicly editable layer). Otherwise credentials come from ARCHIE_PORTAL_USER /
ARCHIE_PORTAL_PASSWORD, or are prompted for; the portal is ARCHIE_PORTAL_URL (default: the City
portal). Nothing secret is printed.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import sys
import warnings

import anyio
import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

import archibald as arc

PORTAL = os.environ.get("ARCHIE_PORTAL_URL", "https://gis.bouldercolorado.gov/portal")
ROWS = 5

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    """Record and print one check."""
    results.append((name, ok, str(detail)))
    print(
        f"  {'PASS' if ok else 'FAIL'}  {name}"
        + (f"  ({detail})" if detail != "" else "")
    )


def make_auth(anonymous: bool) -> arc.NoAuth | arc.PortalTokenAuth:
    """Return NoAuth, or portal token auth from the environment or a prompt."""
    if anonymous:
        return arc.NoAuth()
    username = os.environ.get("ARCHIE_PORTAL_USER") or input("Portal user: ")
    password = os.environ.get("ARCHIE_PORTAL_PASSWORD") or getpass.getpass(
        "Portal password: "
    )
    return arc.PortalTokenAuth(username, password, portal_url=PORTAL)


class RequestLog:
    """Count the client's requests by the last segment of their path."""

    def __init__(self, client: arc.Client) -> None:
        """Wrap client.get and client.post."""
        self.calls: list[str] = []
        for method in ("get", "post"):
            original = getattr(client, method)

            async def counted(endpoint=None, *args, _original=original, **kwargs):
                """Log the request's last path segment, then send it."""
                target = endpoint or kwargs.get("url") or ""
                self.calls.append(str(target).rstrip("/").rsplit("/", 1)[-1])
                return await _original(endpoint, *args, **kwargs)

            setattr(client, method, counted)

    def mark(self) -> int:
        """Return the position to count from."""
        return len(self.calls)

    def count(self, since: int, segment: str) -> int:
        """Count requests to segment since the mark."""
        return sum(1 for call in self.calls[since:] if call == segment)


class Smoke:
    """The layer, its fields, and helpers for building frames and reading back hashes."""

    def __init__(
        self, layer: arc.Layer, args: argparse.Namespace, log: RequestLog
    ) -> None:
        """Keep the layer, the arguments and the request log."""
        self.layer = layer
        self.key = args.key_field
        self.hash = args.hash_field
        self.key_base = args.key_base
        self.log = log
        self.oid = ""
        self.key_is_int = True
        self.hash_length: int | None = None
        self.point = False

    async def setup(self) -> None:
        """Read the layer's metadata and check the key and hash fields."""
        fields = await self.layer.fields()
        defs = {f["name"]: f for f in fields.fields}
        for name in (self.key, self.hash):
            if name not in defs:
                sys.exit(f"{name!r} is not a field of the layer.")
        key_type = defs[self.key]["type"]
        if key_type not in (
            "esriFieldTypeInteger",
            "esriFieldTypeBigInteger",
            "esriFieldTypeString",
        ):
            sys.exit(
                f"--key-field must be an Integer or String field; {self.key!r} is {key_type}."
            )
        self.key_is_int = key_type != "esriFieldTypeString"
        self.hash_length = defs[self.hash].get("length")
        self.oid = await self.layer.objectid_field()
        self.point = await self.layer.geometry_type() == "esriGeometryPoint"
        self.non_string = next(
            (
                f["name"]
                for f in fields.filter(editable=True).fields
                if f["type"] != "esriFieldTypeString" and f["name"] != self.key
            ),
            None,
        )
        print(
            f"layer: {await self.layer.name()} | OID {self.oid} | key {self.key} ({key_type}) | "
            f"hash {self.hash} ({defs[self.hash]['type']}, length {self.hash_length}, "
            f"editable {defs[self.hash].get('editable')}) | point layer: {self.point}"
        )

    def keys(self, count: int) -> list[object]:
        """Return the first count reserved keys."""
        if self.key_is_int:
            return [self.key_base + i for i in range(count)]
        return [f"archie-hash-smoke-{i}" for i in range(count)]

    def digest(self, i: int, version: int) -> str:
        """Return row i's hash at version, cut to the field's length."""
        text = hashlib.md5(f"{i}-{version}".encode()).hexdigest()
        return text[: self.hash_length] if self.hash_length else text

    def frame(self, hashes: list[object]) -> pd.DataFrame:
        """Build a frame of reserved keys and the given hashes, with points on a point layer."""
        df = pd.DataFrame(
            {
                self.key: self.keys(len(hashes)),
                self.hash: pd.Series(hashes, dtype=object),
            }
        )
        if not self.point:
            return df
        points = [Point(-105.27 + i * 0.001, 40.01) for i in range(len(df))]
        return gpd.GeoDataFrame(df, geometry=points, crs=4326)

    def where(self, count: int = ROWS + 1) -> str:
        """Return a where clause matching every reserved key."""
        keys = self.keys(count)
        literals = ", ".join(str(k) if self.key_is_int else f"'{k}'" for k in keys)
        return f"{self.key} IN ({literals})"

    async def stored(self) -> pd.DataFrame:
        """Read the reserved rows' OBJECTID, key and hash, ordered by key."""
        result = await self.layer.query(
            self.where(),
            out_fields=[self.oid, self.key, self.hash],
            return_geometry=False,
        )
        return result.to_frame().sort_values(self.key, ignore_index=True)

    async def upsert(
        self, df: pd.DataFrame, label: str
    ) -> tuple[arc.ApplyEditsResult, int, int]:
        """Upsert df with hash_field, print counts, and return the result and request counts."""
        mark = self.log.mark()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            result = await self.layer.upsert(df, [self.key], hash_field=self.hash)
        edits = self.log.count(mark, "applyEdits")
        queries = self.log.count(mark, "query")
        print(
            f"  {label}: {len(result.add_results)} add(s), {len(result.update_results)} update(s), "
            f"{edits} applyEdits, {queries} query request(s)"
        )
        if result.has_failures:
            print(f"    failures: {result.failed_adds + result.failed_updates}")
        return result, edits, queries


async def scenario_validation(s: Smoke) -> None:
    """A: each bad hash_field raises before any query or edit."""
    print("\nA. validation")
    good = s.frame([s.digest(i, 0) for i in range(ROWS)])
    cases: list[tuple[str, pd.DataFrame, str, str]] = [
        ("missing from df", good.drop(columns=[s.hash]), s.hash, "is not in df"),
        ("a key field", good, s.key, "can't also be one of key_fields"),
    ]
    if s.non_string:
        bad = good.assign(**{s.non_string: 1})
        cases.append(
            (f"not String ({s.non_string})", bad, s.non_string, "editable String field")
        )
    else:
        print("  skip  not String: no editable non-String field besides the key")
    if s.hash_length:
        long = good.copy()
        long.loc[0, s.hash] = "x" * (s.hash_length + 1)
        cases.append(("longer than the field", long, s.hash, "longer than the field"))
    for label, df, hash_field, expected in cases:
        mark = s.log.mark()
        try:
            await s.layer.upsert(df, [s.key], hash_field=hash_field)
            check(f"{label} raises", False, "no error")
        except arc.InvalidParameterError as exc:
            sent = s.log.count(mark, "query") + s.log.count(mark, "applyEdits")
            check(
                f"{label} raises before any request",
                expected in str(exc) and sent == 0,
                f"{sent} request(s)",
            )


async def run(s: Smoke, args: argparse.Namespace) -> None:
    """Run scenarios B-I in order; each builds on the layer state the previous one left."""
    version = [0] * (ROWS + 1)

    def current(count: int = ROWS) -> list[object]:
        """Return each row's hash at its current version."""
        return [s.digest(i, version[i]) for i in range(count)]

    print("\nB. first upsert")
    df = s.frame(current())
    result, _, _ = await s.upsert(df, "first run")
    stored = await s.stored()
    check(
        "adds every row", len(result.add_results) == ROWS and not result.update_results
    )
    check(
        "stores each hash",
        stored[s.hash].tolist() == current(),
        stored[s.hash].tolist(),
    )
    oid_of = dict(zip(stored[s.key], stored[s.oid]))

    print("\nC. same frame again")
    result, edits, queries = await s.upsert(df, "second run")
    unchanged = len(df) - len(result.add_results) - len(result.update_results)
    check("sends no applyEdits", edits == 0, f"{edits} applyEdits")
    check("one lookup query", queries == 1, f"{queries} query request(s)")
    check("unchanged recipe equals len(df)", unchanged == ROWS, unchanged)

    print("\nD. one hash changed")
    version[1] += 1
    result, _, _ = await s.upsert(s.frame(current()), "row 1 changed")
    stored = await s.stored()
    updated = [r.object_id for r in result.update_results]
    check(
        "updates only that row",
        updated == [oid_of[s.keys(ROWS)[1]]] and not result.add_results,
        updated,
    )
    check(
        "stores the new hash",
        stored.loc[1, s.hash] == current()[1],
        stored.loc[1, s.hash],
    )

    print("\nE. null hash on the layer")
    row2 = pd.DataFrame(
        {s.oid: [oid_of[s.keys(ROWS)[2]]], s.hash: pd.Series([None], dtype=object)}
    )
    await s.layer.apply_edits(updates=row2)
    cleared = (await s.stored()).loc[2, s.hash]
    check("layer hash cleared", pd.isna(cleared), cleared)
    result, _, _ = await s.upsert(s.frame(current()), "layer null")
    stored = await s.stored()
    check(
        "updates the row", len(result.update_results) == 1, len(result.update_results)
    )
    check(
        "backfills the hash",
        stored.loc[2, s.hash] == current()[2],
        stored.loc[2, s.hash],
    )

    print("\nF. null hash in df")
    hashes = current()
    hashes[3] = None
    result, _, _ = await s.upsert(s.frame(hashes), "df null")
    check(
        "updates the row", len(result.update_results) == 1, len(result.update_results)
    )
    result, _, _ = await s.upsert(s.frame(hashes), "null on both sides")
    check(
        "updates the row again",
        len(result.update_results) == 1,
        len(result.update_results),
    )
    result, _, _ = await s.upsert(s.frame(current()), "restore")
    check(
        "restoring updates the row",
        len(result.update_results) == 1,
        len(result.update_results),
    )

    print("\nG. integer hash vs stored string")
    hashes = current()
    if s.hash_length is not None and s.hash_length < 5:
        print("  skip  hash field shorter than 5")
    else:
        hashes[4] = "12345"
        await s.upsert(s.frame(hashes), "store '12345'")
        hashes[4] = 12345
        result, edits, _ = await s.upsert(s.frame(hashes), "send 12345")
        check(
            "counts as unchanged",
            edits == 0 and not result.update_results,
            f"{edits} applyEdits",
        )
        hashes[4] = "12345"

    print("\nH. new row beside unchanged ones")
    result, _, _ = await s.upsert(s.frame([*hashes, s.digest(ROWS, 0)]), "add row 5")
    check(
        "adds one, updates none",
        len(result.add_results) == 1 and not result.update_results,
    )

    if not args.sync:
        print("\nI. sync: skipped (pass --sync on a layer holding nothing else)")
        return
    print("\nI. sync")
    total = await s.layer.count()
    if total != ROWS + 1:
        print(
            f"  skip  the layer holds {total} features, not only this script's {ROWS + 1}"
        )
        return
    mark = s.log.mark()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        result = await s.layer.sync(s.frame(hashes), [s.key], hash_field=s.hash)
    print(
        f"  sync: {len(result.add_results)} add(s), {len(result.update_results)} update(s), "
        f"{len(result.delete_results)} delete(s), {s.log.count(mark, 'applyEdits')} applyEdits"
    )
    check(
        "deletes row 5 only",
        not result.add_results
        and not result.update_results
        and len(result.delete_results) == 1,
    )


async def cleanup(s: Smoke) -> None:
    """Delete every reserved row and print what is left."""
    stored = await s.stored()
    if not stored.empty:
        result = await s.layer.apply_edits(deletes=stored[s.oid].tolist())
        ok = sum(1 for r in result.delete_results if r.success)
        print(f"\ncleanup: deleted {ok} of {len(stored)}")
    print(f"leftover smoke rows: {len(await s.stored())}")


async def main() -> None:
    """Parse arguments, run the scenarios, clean up, and print the summary."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "url", nargs="?", default=os.environ.get("ARCHIE_PROBE_LAYER_URL")
    )
    parser.add_argument("--key-field", required=True)
    parser.add_argument("--hash-field", required=True)
    parser.add_argument("--key-base", type=int, default=990000)
    parser.add_argument("--anonymous", action="store_true")
    parser.add_argument("--sync", action="store_true")
    args = parser.parse_args()
    if not args.url:
        parser.error("give a layer URL or set ARCHIE_PROBE_LAYER_URL")

    auth = make_auth(args.anonymous)
    async with arc.Client(auth=auth) as client:
        log = RequestLog(client)
        s = Smoke(arc.Layer.from_url(client, args.url), args, log)
        await s.setup()
        existing = await s.stored()
        if not existing.empty:
            sys.exit(
                f"{len(existing)} feature(s) already use this script's keys; pick another "
                "--key-base or remove them first."
            )
        await scenario_validation(s)
        try:
            await run(s, args)
        finally:
            await cleanup(s)

    failed = [name for name, ok, _ in results if not ok]
    print(
        f"\n{len(results) - len(failed)} passed, {len(failed)} failed"
        + (f": {failed}" if failed else "")
    )
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    anyio.run(main)
