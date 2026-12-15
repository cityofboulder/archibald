"""from_item smoke-test script — builds services and layers from real portal items.

Read-only. Needs two items on one portal:

- ``--layer-item``: an item whose URL ends in a layer id (``.../MapServer/4``).
- ``--service-item``: an item whose URL is a service root, with ``--layer-id``
  one of its layers.

The layer and service classes for each item come from its URL, the way a
caller who doesn't know the class picks one: fetch the item, read its URL.

1. ``Portal.item()`` fetches both items; their URLs pick the classes.
2. ``from_item(item page URL)`` on the layer item returns the layer its URL
   names, and the server agrees on the layer id.
3. ``from_item(ItemInfo)`` on the layer item returns the same layer.
4. ``from_item(..., layer_id=)`` on the service item returns that layer.
5. ``from_item(item page URL with sublayer)`` on the service item returns the
   same layer.
6. The service class's ``from_item`` on the service item returns the service.
7. ``from_item(..., layer_name=)`` on the service item returns the layer with
   that server name. The item's title returns the layer if the service has
   exactly one, and raises otherwise.
8. Misuse raises: ``layer_id`` on the layer item, no layer on the service
   item, ``layer_id`` with ``sublayer``, an unknown ``layer_name``, the
   service class on the layer item, the other server type's class, and
   ``from_url`` on an item page URL.

Items are referenced by item page URL, so anonymous runs work (``NoAuth`` has
no portal URL for bare ids).

Usage:
    uv run python scripts/smoke_test_from_item.py \\
        --portal-url https://org.maps.arcgis.com \\
        --layer-item 0123456789abcdef0123456789abcdef \\
        --service-item fedcba9876543210fedcba9876543210 \\
        --layer-id 0

    # Authenticated, for private items:
    uv run python scripts/smoke_test_from_item.py \\
        --portal-url https://gis.example.gov/portal \\
        --layer-item 0123456789abcdef0123456789abcdef \\
        --service-item fedcba9876543210fedcba9876543210 \\
        --layer-id 2 \\
        --username py_automation \\
        --password secret
"""

import argparse
import sys
from collections.abc import Awaitable

import anyio

from archibald.auth import NoAuth, PortalTokenAuth
from archibald.client import ArchieClient
from archibald.exceptions import InvalidParameterError, InvalidServiceURL
from archibald.models import ItemInfo
from archibald.portal import Portal
from archibald.services import (
    FeatureLayer,
    FeatureService,
    MapLayer,
    MapService,
)

_SEP = "-" * 60
_CLASSES = {
    "featureserver": (FeatureService, FeatureLayer),
    "mapserver": (MapService, MapLayer),
}


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="from_item smoke test: services and layers from portal items."
    )
    parser.add_argument(
        "--portal-url",
        required=True,
        help="Portal root, e.g. https://org.maps.arcgis.com or https://host/portal.",
    )
    parser.add_argument(
        "--layer-item",
        required=True,
        help="Id of an item whose URL ends in a layer id.",
    )
    parser.add_argument(
        "--service-item",
        required=True,
        help="Id of an item whose URL is a FeatureServer or MapServer root.",
    )
    parser.add_argument(
        "--layer-id",
        type=int,
        required=True,
        help="A layer id of the --service-item service.",
    )
    parser.add_argument(
        "--username",
        default=None,
        help="Portal username. Omit for public items.",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Portal password. Omit for public items.",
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


def _classes(info: ItemInfo) -> tuple[type, type]:
    """Return the (service, layer) classes for an item's URL.

    Raises:
        SystemExit: If the URL isn't a FeatureServer or MapServer.
    """
    url = (info.url or "").lower()
    for segment, classes in _CLASSES.items():
        if f"/{segment}" in url:
            return classes
    sys.exit(f"Item {info.id} URL is not a FeatureServer or MapServer: {info.url}")


def _other_layer_class(layer_cls: type) -> type:
    """Return the layer class for the other server type."""
    return MapLayer if layer_cls is FeatureLayer else FeatureLayer


async def _check_layer(label: str, build: Awaitable, layer_id: int) -> bool:
    """Build a layer and check that both it and its server report *layer_id*."""
    print(f"\n  {label}")
    layer = await build
    server_id = (await layer._get_layer_metadata()).get("id")
    print(f"  class {type(layer).__name__}, path {layer._layer_path}")
    print(
        f"  layer id expected {layer_id}, built {layer._layer_id}, server {server_id}"
    )
    return _report(layer._layer_id == layer_id == server_id)


async def _check_raises(
    label: str, build: Awaitable, error: type[Exception], match: str
) -> bool:
    """Check that awaiting *build* raises *error* with *match* in its message."""
    print(f"\n  {label}")
    try:
        await build
    except error as exc:
        print(f"  {type(exc).__name__}: {exc}")
        return _report(match in str(exc))
    print(f"  no {error.__name__} raised")
    return _report(False)


async def _from_url(cls: type, client: ArchieClient, url: str) -> object:
    """Await-able wrapper so the sync from_url fits _check_raises."""
    return cls.from_url(client, url)


async def main(args: argparse.Namespace) -> None:
    """Run the from_item checks and report the outcome."""
    if args.username and args.password:
        auth = PortalTokenAuth(args.username, args.password, portal_url=args.portal_url)
    else:
        auth = NoAuth()
    portal_url = args.portal_url.rstrip("/")
    layer_page = f"{portal_url}/home/item.html?id={args.layer_item}"
    service_page = f"{portal_url}/home/item.html?id={args.service_item}"
    results: list[bool] = []

    async with ArchieClient(auth) as client:
        portal = Portal(client, portal_url=portal_url)

        _section("1. ITEMS")
        layer_info = await portal.item(args.layer_item)
        service_info = await portal.item(args.service_item)
        for info in (layer_info, service_info):
            print(f"  {info.id}  {info.type!r:<20} {info.url}")
        layer_service_cls, layer_cls = _classes(layer_info)
        service_cls, service_layer_cls = _classes(service_info)
        url_layer_id = int(layer_info.url.rstrip("/").rsplit("/", 1)[-1])
        print(f"  layer item   -> {layer_cls.__name__}, layer {url_layer_id}")
        print(f"  service item -> {service_cls.__name__}")
        results.append(_report(service_info.url.rstrip("/").lower().endswith("server")))

        _section("2-5. LAYERS")
        results.append(
            await _check_layer(
                "2. layer item page URL",
                layer_cls.from_item(client, layer_page),
                url_layer_id,
            )
        )
        results.append(
            await _check_layer(
                "3. layer item ItemInfo",
                layer_cls.from_item(client, layer_info),
                url_layer_id,
            )
        )
        results.append(
            await _check_layer(
                "4. service item, layer_id",
                service_layer_cls.from_item(
                    client, service_info, layer_id=args.layer_id
                ),
                args.layer_id,
            )
        )
        results.append(
            await _check_layer(
                "5. service item page URL with sublayer",
                service_layer_cls.from_item(
                    client, f"{service_page}&sublayer={args.layer_id}"
                ),
                args.layer_id,
            )
        )

        _section("6. SERVICE")
        service = await service_cls.from_item(client, service_page)
        metadata = await service._get_service_metadata()
        print(f"  class {type(service).__name__}, path {service._service_path}")
        print(f"  server reports {len(metadata.get('layers', []))} layers")
        results.append(_report(isinstance(service, service_cls)))

        _section("7. LAYER NAME")
        layers = await service.layers()
        names = {layer.layer_id: await layer.name() for layer in layers}
        print(f"  item title {service_info.title!r}, layers {names}")
        results.append(
            await _check_layer(
                f"layer_name={names[args.layer_id]!r}",
                service_layer_cls.from_item(
                    client, service_info, layer_name=names[args.layer_id]
                ),
                args.layer_id,
            )
        )
        by_title = service_layer_cls.from_item(
            client, service_info, layer_name=service_info.title
        )
        if len(layers) == 1 or service_info.title in names.values():
            results.append(
                await _check_layer("layer_name=item title", by_title, args.layer_id)
            )
        else:
            results.append(
                await _check_raises(
                    "layer_name=item title, several layers",
                    by_title,
                    InvalidParameterError,
                    "the item's title",
                )
            )

        _section("8. MISUSE RAISES")
        results.append(
            await _check_raises(
                "layer_id on the layer item",
                layer_cls.from_item(client, layer_info, layer_id=url_layer_id),
                InvalidParameterError,
                "already points at layer",
            )
        )
        results.append(
            await _check_raises(
                "no layer on the service item",
                service_layer_cls.from_item(client, service_info),
                InvalidParameterError,
                "points at the service",
            )
        )
        results.append(
            await _check_raises(
                "layer_id with sublayer",
                service_layer_cls.from_item(
                    client,
                    f"{service_page}&sublayer={args.layer_id}",
                    layer_id=args.layer_id,
                ),
                InvalidParameterError,
                "only one of",
            )
        )
        results.append(
            await _check_raises(
                "unknown layer_name",
                service_layer_cls.from_item(
                    client, service_info, layer_name="no such layer"
                ),
                InvalidParameterError,
                "has no layer named",
            )
        )
        results.append(
            await _check_raises(
                "service class on the layer item",
                layer_service_cls.from_item(client, layer_info),
                InvalidServiceURL,
                "names layer",
            )
        )
        results.append(
            await _check_raises(
                "other server type's layer class",
                _other_layer_class(layer_cls).from_item(client, layer_info),
                InvalidServiceURL,
                "Expected path ending in",
            )
        )
        results.append(
            await _check_raises(
                "from_url on an item page URL",
                _from_url(layer_cls, client, layer_page),
                InvalidServiceURL,
                "is a portal item page",
            )
        )

    _section("RESULT")
    if all(results):
        print(f"  PASSED — all {len(results)} checks.")
    else:
        print(
            f"  FAILED — {results.count(False)} of {len(results)} checks (see above)."
        )
        sys.exit(1)


if __name__ == "__main__":
    anyio.run(main, parse_args())
