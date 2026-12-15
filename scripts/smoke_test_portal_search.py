"""Portal search smoke-test script — finds services by search and opens them.

Read-only. Runs the path an MCP agent takes: search a portal, open a service
from a hit, list its layers, and open one by name.

1. ``Portal.org_id()`` returns an organization id.
2. ``search(text, types=...)`` returns hits of only those types.
3. ``search(title=text)`` matches no more items than ``search(text)``.
4. ``search(types=..., limit=None)`` returns every service once.
5. ``search(text, outside_org=True)`` matches at least as many items.
6. A service hit opens with ``Service.from_item``, ``service.layers()`` lists
   its layers, and ``Layer.from_item(layer_name=)`` opens one of them.
7. A hit that points at one layer (``ItemInfo.is_layer``) opens with
   ``Layer.from_item``, and ``Service.from_item`` raises and says so.

Checks 6 and 7 use the first hit that works, since portals list items whose
service is gone or private, and print the ones they pass over. Check 7 is
skipped if no service item points at a layer.

Usage:
    uv run python scripts/smoke_test_portal_search.py \\
        --portal-url https://org.maps.arcgis.com --text trails

    # Signed in, on the default portal (https://www.arcgis.com). Prompts for
    # the password. Shows whether that portal reports the user's organization:
    uv run python scripts/smoke_test_portal_search.py \\
        --text trails --username jdoe
"""

import argparse
import getpass
import sys
from collections.abc import Iterable

import anyio
import httpx

from archibald import Layer, Service
from archibald.auth import NoAuth, PortalTokenAuth
from archibald.client import ArchieClient
from archibald.exceptions import ArchieError, InvalidServiceURL
from archibald.models import ItemInfo
from archibald.portal import Portal

_SEP = "-" * 60
_SERVICE_TYPES = ("Feature Service", "Map Service")


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Portal search smoke test: search, then open what it finds."
    )
    parser.add_argument(
        "--portal-url",
        default="https://www.arcgis.com",
        help="Portal root. Defaults to ArcGIS Online, which needs a sign-in here.",
    )
    parser.add_argument(
        "--text", required=True, help="Words that some of the org's services match."
    )
    parser.add_argument(
        "--username", default=None, help="Portal username. Omit to run anonymously."
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Portal password. Prompted for when only --username is given.",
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


async def _open_service(
    client: ArchieClient, items: Iterable[ItemInfo]
) -> tuple[ItemInfo, tuple[Layer, ...]] | None:
    """Return the first item whose service opens and has layers, and its layers."""
    for item in items:
        try:
            service = await Service.from_item(client, item)
            layers = await service.layers()
        except (ArchieError, httpx.HTTPError) as exc:
            print(f"  passed over {item.title!r}: {type(exc).__name__}: {exc}")
            continue
        if layers:
            return item, layers
        print(f"  passed over {item.title!r}: no layers")
    return None


async def _open_layer(
    client: ArchieClient, items: Iterable[ItemInfo]
) -> tuple[ItemInfo, Layer] | None:
    """Return the first item whose layer opens and whose server answers."""
    for item in items:
        try:
            layer = await Layer.from_item(client, item)
            await layer.name()
        except (ArchieError, httpx.HTTPError) as exc:
            print(f"  passed over {item.title!r}: {type(exc).__name__}: {exc}")
            continue
        return item, layer
    return None


async def _check_service_hit(client: ArchieClient, items: Iterable[ItemInfo]) -> bool:
    """Check 6: open a service hit, list its layers, and open one by name."""
    opened = await _open_service(client, items)
    if opened is None:
        print("  no service hit could be opened")
        return _report(False)
    item, layers = opened
    names = [await layer.name() for layer in layers]
    print(f"  {item.title!r} ({item.type}) -> {item.url}")
    print(f"  {len(layers)} layers: {names[:5]}")
    unique = next((i for i, name in enumerate(names) if names.count(name) == 1), None)
    if unique is None:
        print("  no layer has a name of its own")
        return _report(False)
    layer = await Layer.from_item(client, item, layer_name=names[unique])
    print(
        f"  layer_name={names[unique]!r}: expected layer {layers[unique].layer_id}, "
        f"opened {layer.layer_id}"
    )
    return _report(layer.layer_id == layers[unique].layer_id)


async def _check_layer_hit(client: ArchieClient, items: list[ItemInfo]) -> bool | None:
    """Check 7: open a hit that points at one layer; None when there are none."""
    if not items:
        print("  skipped: no service item points at a layer")
        return None
    opened = await _open_layer(client, items)
    if opened is None:
        print("  no layer hit could be opened")
        return _report(False)
    item, layer = opened
    print(f"  {item.title!r} ({item.type}) -> {item.url}")
    print(f"  opened layer {layer.layer_id}, {await layer.name()!r}")
    try:
        await Service.from_item(client, item)
    except InvalidServiceURL as exc:
        print(f"  Service.from_item raised: {exc}")
        return _report("use Layer.from_item()" in str(exc))
    print("  Service.from_item didn't raise")
    return _report(False)


async def main(args: argparse.Namespace) -> None:
    """Run the search checks and report the outcome."""
    if args.username:
        password = args.password or getpass.getpass(f"Password for {args.username}: ")
        auth = PortalTokenAuth(args.username, password, portal_url=args.portal_url)
    else:
        auth = NoAuth()
    results: list[bool] = []

    async with ArchieClient(auth) as client:
        portal = Portal(client, portal_url=args.portal_url)

        _section("1. ORGANIZATION")
        org_id = await portal.org_id()
        print(f"  {args.portal_url}: org id {org_id!r}")
        results.append(_report(org_id is not None))
        if org_id is None:
            sys.exit(
                "ABORT: no organization to search. Pass an organization's "
                "--portal-url, or sign in."
            )

        _section(f"2. search({args.text!r}, types={_SERVICE_TYPES}, limit=10)")
        found = await portal.search(args.text, types=_SERVICE_TYPES, limit=10)
        print(f"  {len(found.items)} of {found.total}")
        for item in found.items:
            print(f"    {item.title!r} ({item.type}, is_layer={item.is_layer})")
        results.append(
            _report(
                bool(found.items)
                and {item.type for item in found.items} <= set(_SERVICE_TYPES)
            )
        )

        _section(f"3. search(title={args.text!r})")
        by_text = await portal.search(args.text, limit=1)
        by_title = await portal.search(title=args.text, limit=1)
        print(f"  anywhere {by_text.total}, in the title {by_title.total}")
        results.append(_report(by_title.total <= by_text.total))

        _section(f"4. search(types={_SERVICE_TYPES}, limit=None)")
        services = await portal.search(types=_SERVICE_TYPES, limit=None)
        unique = len({item.id for item in services.items})
        print(f"  {len(services.items)} of {services.total}, {unique} different")
        results.append(
            _report(len(services.items) == services.total == unique and unique > 0)
        )

        _section(f"5. search({args.text!r}, outside_org=True)")
        outside = await portal.search(args.text, outside_org=True, limit=1)
        print(f"  in the org {by_text.total}, outside too {outside.total}")
        results.append(_report(outside.total >= by_text.total))

        _section("6. OPEN A SERVICE, THEN ONE OF ITS LAYERS BY NAME")
        results.append(
            await _check_service_hit(
                client, (item for item in found.items if not item.is_layer)
            )
        )

        _section("7. OPEN A HIT THAT POINTS AT ONE LAYER")
        layer_result = await _check_layer_hit(
            client, [item for item in services.items if item.is_layer]
        )
        if layer_result is not None:
            results.append(layer_result)

    _section("RESULT")
    skipped = " (1 skipped)" if layer_result is None else ""
    if all(results):
        print(f"  PASSED — all {len(results)} checks{skipped}.")
    else:
        print(
            f"  FAILED — {results.count(False)} of {len(results)} checks "
            f"(see above){skipped}."
        )
        sys.exit(1)


if __name__ == "__main__":
    anyio.run(main, parse_args())
