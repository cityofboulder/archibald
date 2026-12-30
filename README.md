# archibald

[![PyPI](https://img.shields.io/pypi/v/archibald.svg)](https://pypi.org/project/archibald/)
[![Python](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/cityofboulder/archibald/blob/main/LICENSE)
[![Docs](https://img.shields.io/badge/docs-github%20pages-blue)](https://cityofboulder.github.io/archibald/)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/archibald?period=total&units=INTERNATIONAL_SYSTEM&left_color=GREY&right_color=ORANGE&left_text=downloads)](https://pepy.tech/projects/archibald)

An async Python client for interacting with ESRI ArcGIS REST APIs, designed around a
dataframe-first approach for seamless analysis and data editing with `pandas` and `geopandas`.

## Why archibald?

Esri's official [`arcgis`](https://developers.arcgis.com/python/) Python library is comprehensive,
but it comes with tradeoffs that make it difficult to use in modern data engineering contexts.
`archibald` is/has:

- **Async first.** Every call blocks in `arcgis`, which makes concurrent operations across multiple
  layers awkward, expensive, and time-consuming. archibald is `async`-native throughout.
- **Light.** The `arcgis` package pulls in hundreds of megabytes of dependencies — map
  rendering, notebook widgets, spatial analysis services, and more. archibald's dependency
  surface is `httpx`, `pandas`, and `geopandas`. Ideal for AWS Lambdas and other contexts
  where bloat comes at a premium.
- **Clear error handling.** Esri's API frequently returns HTTP 200 responses with embedded
  error bodies that the official library doesn't always surface. archibald treats these as
  first-class exceptions with a typed hierarchy.
- **Robust DataFrame integration.** The official library's `SpatialDataFrame` type has
  historically been finicky. archibald deals entirely in `pd.DataFrame` and `gpd.GeoDataFrame`
  objects.
- **Editing that meets you at the DataFrame.** Pass a GeoDataFrame and archibald handles
  the rest: geometry serialization, field type coercion, and validation before anything
  hits the wire. Write operations range from fine-grained `apply_edits()` to a full
  DataFrame `sync()`, all returning structured results with per-operation failure details.

`archibald` is deliberately narrow in scope: finding FeatureServer and MapServer services,
working with their data, and geocoding, done well. It is not a replacement for the full `arcgis` SDK if you
need portal administration, hosted notebooks, or Esri's spatial analysis services.

## Installation

```bash
pip install archibald
```

Or with `uv`:

```bash
uv add archibald
```

## Quick Start

```python
import archibald as arc

auth = arc.PortalTokenAuth("your_username", "your_password")  # ArcGIS Online

async with arc.Client(auth) as client:
    layer = arc.Layer.from_url(
        client,
        "https://services.arcgis.com/myOrg/arcgis/rest/services/MyService/FeatureServer/0",
    )

    # Query features and convert to a pandas DataFrame
    result = await layer.query("1=1")
    df = result.to_frame()

    # Or work with spatial data as a GeoDataFrame
    gdf = result.to_geodataframe()

    # Bulk insert from a DataFrame
    edits = await layer.append(df.head(5).copy())
```

## Authentication

The auth says where you sign in; the client, or each service's URL, says where your services
are. See [Authentication](https://cityofboulder.github.io/archibald/usage/client/#authentication) in the usage guide for how to tell which
auth you need, and which hosts receive the token.

**NoAuth** — for public services. It's the default when a client is given no auth:

```python
auth = arc.NoAuth()
```

**PortalTokenAuth** — for an ArcGIS Online or ArcGIS Enterprise portal account:

```python
auth = arc.PortalTokenAuth(
    "your_username",
    "your_password",
    portal_url="https://gis.example.com/portal",  # optional; defaults to ArcGIS Online
)
```

**ServerTokenAuth** — for an account on a standalone ArcGIS Server:

```python
auth = arc.ServerTokenAuth(
    "your_username",
    "your_password",
    server_url="https://gis.example.com/arcgis",
)
```

**Custom auth** — implement the `ArcGISAuth` abstract base class to plug in your own token
strategy (API keys, OAuth2, keyring-backed credentials, etc.):

```python
class MyCustomAuth(arc.ArcGISAuth):
    async def get_token(self) -> str:
        # your token logic

    async def force_refresh(self) -> None:
        # refresh logic
```

## Services

### Finding services

Open a service or layer from whatever you start with:

```python
# A REST URL
layer = arc.Layer.from_url(client, "https://host/arcgis/rest/services/Parks/FeatureServer/0")

# A portal item, found by search or by id
portal = arc.Portal(client)
found = await portal.search("trails", types="Feature Service")
service = await arc.Service.from_item(client, found.items[0])

# A server's services directory
server = arc.Server(client, server_url="https://host/arcgis")
listing = await server.walk()
service = server.service("Parks/Trails/FeatureServer")
```

See [Finding services](https://cityofboulder.github.io/archibald/usage/finding-services/) for item layers, folders and search options.

### Services and layers

`Service` is a FeatureServer or MapServer, and `Layer` is one layer or table in it. What a
layer can do comes from its metadata, and a method it can't run raises `LayerCapabilityError`
before any request is sent.

```python
service = arc.Service.from_url(client, "https://host/arcgis/rest/services/Parks/FeatureServer")
layer = service.layer(0)
layers = await service.layers()  # every layer and table, in one request
```

All layers expose:

- `query()` — retrieve features with optional filtering and field selection
- `count()`, `ids()` — the number or object IDs of the matching features
- `extent()` — the bounding box of the matching features
- `distinct()` — the unique value combinations of some fields
- `statistics()` — aggregates such as counts, sums, averages and percentiles, optionally grouped
- `fields()` — introspect layer schema
- `crs()` — coordinate reference system metadata
- `query_attachments()` — list attachment metadata for one or more features

Layers that allow editing (usually FeatureServer layers) also support a layered write API:

- `apply_edits()` — fine-grained control over add/update/delete in a single call
- `append()` — bulk insert from a DataFrame
- `upsert()` — insert or update based on key fields
- `sync()` — reconcile a DataFrame with the service: adds missing records, updates changed
  ones, deletes removed ones
- `add_attachments()` — attach files to one or more features
- `update_attachments()` — replace existing attachment files
- `delete_attachments()` — remove attachments from features

The 1.x classes `FeatureLayer`, `MapLayer`, `FeatureService`, `MapService` and `BaseLayer`
still work, but are deprecated. See [Older classes](https://cityofboulder.github.io/archibald/usage/services-and-layers/#older-classes) for what replaces
each.

### Geocoding

`GeocodeService` is a locator, which turns addresses into locations and back:

```python
locator = arc.GeocodeService.from_url(client, "https://host/arcgis/rest/services/City/GeocodeServer")

# Geocode a DataFrame's addresses; each row keeps its own columns and gains a match
result = await locator.geocode(df, address_column="address")
gdf = result.to_geodataframe()

# Find the address nearest each point
result = await locator.reverse_geocode(gdf_of_points)
```

- `suggest()` — complete partly typed text
- `find_candidates()` — every place that may be one address
- `geocode()` — the best match for each of many addresses, sent in batches
- `reverse_geocode()` — the address at or near each point

Esri's World geocoder works too, but can cost ArcGIS Online credits. See
[Geocoding](https://cityofboulder.github.io/archibald/usage/geocoding/) for this, and for how to read the results.

## Data Models

**QueryResult** — returned by `query()` and `distinct()`:

```python
result = await layer.query("population > 10000")

df = result.to_frame()          # pandas DataFrame
gdf = result.to_geodataframe()  # GeoDataFrame (when geometry is present)

# Access raw features and field metadata
features = result.features
fields = result.fields
```

**ExtentResult** — returned by `extent()`:

```python
ext = await layer.extent("population > 10000", out_sr=4326)

ext.xmin, ext.ymin, ext.xmax, ext.ymax  # bounds (None when nothing matches)
polygon = ext.to_shapely()              # shapely Polygon
```

**StatisticsResult** — returned by `statistics()`, with stats in pandas named-aggregation style:

```python
result = await layer.statistics(
    {"n": ("OBJECTID", "count"), "p25_pop": ("population", "percentile_continuous", 0.25)},
    group_by="county",
)

df = result.to_frame()  # one row per county
```

**ApplyEditsResult** — returned by `apply_edits()`, `append()`, `upsert()`, and `sync()`:

```python
edits = await layer.apply_edits(adds=[...], updates=[...], deletes=[...])

if edits.has_failures:
    print("Failed adds:", edits.failed_adds)
    print("Failed updates:", edits.failed_updates)
    print("Failed deletes:", edits.failed_deletes)
```

**FieldsResult** — layer schema information:

```python
fields = await layer.fields()

field_names = fields.names
numeric_fields = fields.filter(
    types=["esriFieldTypeSmallInteger", "esriFieldTypeInteger"]
)
df = fields.to_frame()
```

**GeocodeResult** — returned by `geocode()`, with one item per input row:

```python
result = await locator.geocode(df, address_column="address")

df = result.to_frame()  # your columns, plus status, address, score and location
to_check = result.filter(statuses=["tied", "unmatched"])

if result.has_failures:
    print("Failed rows:", result.filter(statuses="failed").to_frame())
```

**AttachmentsQueryResult** — returned by `query_attachments()`:

```python
result = await layer.query_attachments(definition_expression="status = 'open'")

df = result.to_frame()                          # camelCase column names
df = result.to_frame(use_field_names=True)      # ESRI attachment-table field names
```

**AttachmentsResult** — returned by `add_attachments()`, `update_attachments()`, and
`delete_attachments()`:

```python
result = await layer.add_attachments(
    object_ids=42,
    files=Path("photo.jpg"),
)

if result.has_failures:
    print("Failed attachments:", result.failed)

df = result.to_frame()
```

All three attachment write methods accept the same three calling modes:

- **Single** — one object ID and one file
- **Fan-out** — one object ID and multiple files (all attached to the same feature)
- **Multi** — parallel iterables of object IDs and files (one file per feature, run
  concurrently)

## Error Handling

archibald raises typed exceptions for both Esri service errors and client-side errors, including
the common case of HTTP 200 responses that contain embedded error payloads.

```python
try:
    result = await layer.query(where="invalid syntax")
except arc.ArcGISError as e:
    print(f"Error {e.code}: {e.message}")
```

The `ArcGISError` hierarchy:

| Exception | When it's raised |
|---|---|
| `TokenExpiredError` | Token has expired (archibald auto-refreshes and retries) |
| `TokenMissingError` | Token required but not present |
| `AuthorizationError` | Insufficient permissions for the operation |
| `NotFoundError` | Resource not found |
| `ServiceError` | Other Esri service errors |

`ArchieClientError` and its subclasses cover archibald-originated errors (invalid parameters,
unsupported capabilities, etc.).

## Contributing

See [CONTRIBUTING.md](https://github.com/cityofboulder/archibald/blob/main/CONTRIBUTING.md) for
guidance on setting up a development environment, running tests, and submitting pull requests.

## Changelog

See [CHANGELOG.md](https://github.com/cityofboulder/archibald/blob/main/CHANGELOG.md) for
release notes and version history.

## License

MIT — see [LICENSE](https://github.com/cityofboulder/archibald/blob/main/LICENSE) for details.