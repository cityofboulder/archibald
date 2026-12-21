# Usage Guide

## Introduction

This guide walks through the full workflow: signing in, finding a service, querying data, editing features, and handling errors.

`archibald` is built around object injection. An auth signs requests, a `Client` sends them, and every portal, server, service and layer is given the client it works through:

```python
import archibald as arc

async with arc.Client() as client:
    layer = arc.Layer.from_url(
        client,
        "https://services.arcgis.com/myOrg/arcgis/rest/services/Parks/FeatureServer/0",
    )
    result = await layer.query("status = 'open'")
```

---

## Authentication

An `ArcGISAuth` signs the requests a `Client` sends. Two places matter, and they are often on different hosts:

- **Where you sign in**: the portal (ArcGIS Online or ArcGIS Enterprise) or the standalone ArcGIS Server that holds your account. It goes on the auth.
- **Where your services are**: the ArcGIS Server that hosts them, at `https://host/.../rest/services`. It goes into each service's URL.

An ArcGIS Online account signs in at `https://www.arcgis.com` and its hosted services live on `https://services[N].arcgis.com`. An ArcGIS Enterprise account might sign in at `https://gis.example.com/portal` and find its services at `https://gis.example.com/server/rest/services`.

### Public services

Use `NoAuth` for services that need no credentials, such as most ESRI Open Data layers. It's also what a client uses when given no auth.

```python
import archibald as arc

auth = arc.NoAuth()
```

### Signing in to a portal

Use `PortalTokenAuth` for an ArcGIS Online account, or an ArcGIS Enterprise portal account. Servers federated with a portal take the portal's tokens.

```python
auth = arc.PortalTokenAuth(
    "your_username",
    "your_password",
    portal_url="https://gis.example.com/portal",  # omit for ArcGIS Online
    expiration=60,  # token lifetime in minutes; default is 60
)
```

Tokens come from the portal's `generateToken` endpoint, and are cached and refreshed before they expire.

### Signing in to a standalone server

Use `ServerTokenAuth` for an account on an ArcGIS Server that belongs to no portal. `server_url` is the part of a service URL before `/rest/services`:

```python
auth = arc.ServerTokenAuth(
    "your_username",
    "your_password",
    server_url="https://gis.example.com/arcgis",
)
```

A `server_url` that includes `/rest` raises `ConfigurationError`.

### Which one?

If you don't know whether a server belongs to a portal, ask it. `Server.info()` sends no token, so it works before you have credentials:

```python
async with arc.Client() as client:
    server = arc.Server(client, server_url="https://gis.example.com/arcgis")
    info = await server.info()

info.owning_portal_url  # "https://gis.example.com/portal", or None
info.token_service_url  # where the server says its tokens come from
```

With an `owning_portal_url`, sign in with `PortalTokenAuth(portal_url=...)` at that portal. Without one, the server is standalone: use `ServerTokenAuth`. These values are the server's own claims, which any server can make up, so confirm them with whoever runs it before sending it a password.

### Where the token goes

The client sends the token only to hosts it trusts:

- the host of the auth's `portal_url` or `server_url`;
- any `*.arcgis.com` host, over https, when one of those is on `arcgis.com`, so an ArcGIS Online sign-in reaches its hosted services.

The token never goes over http, unless the URL you configured for that host uses http. A request to any other host is sent without a token: public services still answer, and a secured one raises `TokenMissingError` with a message saying why no token was sent.

If your portal signs you in for a server on a different host, `Client` won't send that server the token. Use the 1.x `ArchieClient(base_url, auth)` with the server's `base_url` for now, and [open an issue](https://github.com/cityofboulder/archibald/issues) so `Client` gets a way to name it.

### Custom authentication

Subclass `ArcGISAuth` to implement any other token flow (OAuth, API keys, etc.):

```python
class MyAuth(arc.ArcGISAuth):
    async def get_token(self) -> str:
        # return a valid token string
        ...

    async def force_refresh(self) -> None:
        # invalidate any cache and fetch a fresh token
        ...
```

Override the `portal_url` or `server_url` property too if the tokens belong to a portal or server: the client trusts that host, and `Portal` and `Server` use it as their default.

---

## Client

`Client` sends every request: it adds the token, enforces the response format, refreshes expired tokens and maps ESRI errors to exceptions. Its signature is `Client(auth=None, *, ...)`, and `auth` defaults to `NoAuth()`.

Services and layers take full URLs, so the client needs no base URL: use `from_url()`, `from_item()` or `server.service()` to get one.

The other options (timeouts, concurrency limits, [batching defaults](#batching-and-server-side-async)) are in the [Client reference](api/client.md).

### As a context manager (recommended)

The context manager ensures the underlying HTTP connection pool is properly closed:

```python
async with arc.Client(auth) as client:
    service = arc.Service.from_url(
        client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
    )
```

### Manual lifecycle

If you need to hold a client across multiple scopes, manage it manually:

```python
client = arc.Client(auth)
try:
    ...
finally:
    await client.aclose()
```

### `ArchieClient`

`ArchieClient(base_url, auth, ...)` is the 1.x client. It still works, joining service paths to `base_url` and sending its host the token, but it emits a `DeprecationWarning` and will be removed in 2.0. To move to `Client`, drop `base_url` and give each service its full URL:

```python
# 1.x
client = arc.ArchieClient("https://gis.example.com/server/rest/services", auth)
service = arc.FeatureService(client, "Parks/FeatureServer")

# Now
client = arc.Client(auth)
service = arc.Service.from_url(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
)
```

---

## Finding services

There are three ways to a service or layer, depending on what you start with: its URL, a portal item, or the server it's on.

### From a URL

`Service.from_url()` and `Layer.from_url()` take an absolute REST URL, such as one copied from a browser. A query string or fragment is ignored, including a token, since requests authenticate through the client.

```python
service = arc.Service.from_url(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
)
layer = arc.Layer.from_url(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer/0"
)
```

### From a portal item

`Portal` searches and looks up items on ArcGIS Online or an ArcGIS Enterprise portal. Its URL defaults to the auth's `portal_url`:

```python
portal = arc.Portal(client)
found = await portal.search("trails", types="Feature Service", limit=10)

found.total                                   # how many items matched in all
found.to_frame()[["id", "title", "owner", "url"]]
```

An item must match every argument given, and several values in one argument mean any of them. `text` searches anywhere in an item; `title`, `tags`, `owner`, `types`, `group_ids`, `exclude` and the `created_*`/`modified_*` dates narrow it. Values are plain words: wildcards and ESRI search syntax aren't supported. Only items the caller can see are found.

A search covers the portal's own organization unless you pass `outside_org=True`. Anonymous ArcGIS Online (`https://www.arcgis.com`) reports no organization, so either pass `outside_org=True` or point the portal at an organization's URL: `arc.Portal(client, portal_url="https://myorg.maps.arcgis.com")`.

`portal.item(item_id)` fetches one item, and `portal.item_groups(item_id)` the groups it's shared with. Both `item()` and `search()` take `fetch_groups=True` to fill `ItemInfo.groups`, at one more request per item.

Open an item with `Layer.from_item()` if its `is_layer` is True (its URL ends in a layer id), and with `Service.from_item()` otherwise. Don't go by the item's `type`: a "Feature Service" item can point at a single layer, or at a MapServer.

```python
item = found.items[0]

if item.is_layer:
    layer = await arc.Layer.from_item(client, item)
else:
    service = await arc.Service.from_item(client, item)
```

You don't need to search first. Both methods take any of these:

- an `ItemInfo` from `search()` or `item()`;
- an item id, such as `"0123456789abcdef0123456789abcdef"`, which is looked up on the auth's portal;
- an item page URL, such as `"https://myorg.maps.arcgis.com/home/item.html?id=0123456789abcdef0123456789abcdef"`, which is looked up on the portal in the URL.

When the item points at a whole service, `Layer.from_item()` needs to be told which layer to open, even if the service has only one. Pass `layer_id` or `layer_name`, or use an item page URL that includes `sublayer`:

```python
layer = await arc.Layer.from_item(
    client, "0123456789abcdef0123456789abcdef", layer_name="Trailheads"
)
```

`layer_name` is the layer's name on the server, case-sensitive, and costs one request for the service's layers. The item's host gets the token only if the client already [trusts it](#where-the-token-goes).

### From a server directory

`Server` lists the folders and services of an ArcGIS Server. Its URL is the part before `/rest/services`, and defaults to the auth's `server_url`. `Server.from_url()` takes any REST URL on the server instead.

```python
server = arc.Server(client, server_url="https://gis.example.com/arcgis")

await server.folders()                 # ("Hydrology", "Parks", ...)
await server.services("Parks")         # the services in one folder
listing = await server.walk()          # every folder and service

for info in listing.services:
    print(info.folder, info.name, info.type)
```

`walk()` lists the root, then every folder concurrently. A folder the caller can't read is skipped and named in `listing.inaccessible_folders`. Listings include every service type, not only FeatureServers and MapServers.

If the server's host isn't one the client [sends the token to](#where-the-token-goes), the listing is made without a token. This means it only shows public services, and nothing tells you the secured ones are missing.

`server.service()` opens a FeatureServer or MapServer, by its path under `rest/services` or from a `ServiceInfo`:

```python
trails = server.service("Parks/Trails/FeatureServer")

maps = [info for info in listing.services if info.type == "MapServer"]
service = server.service(maps[0])
```

The other way round, `service.server` is the server a service is on.

---

## Services and layers

A *service* is a FeatureServer or MapServer, and a *layer* is one layer or table in it. `Service` and `Layer` cover both kinds: what a service or layer can do comes from its metadata, not its class. A layer that can't run a method, such as editing a MapServer layer, raises `LayerCapabilityError` before sending a request.

### Services

```python
service = arc.Service(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
)
service.kind  # "FeatureServer"

crs = await service.crs()
description = await service.description()
max_records = await service.max_record_count()
```

The constructor takes the URL as given; `Service.from_url()` also strips a query string, token or fragment, as in a URL copied from a browser. A URL that ends in neither `FeatureServer` nor `MapServer` raises `InvalidServiceURL`.

### Layers

```python
layer = service.layer(0)          # sends no request

for layer in await service.layers():
    print(layer.layer_id, await layer.name(), await layer.layer_type())
```

`layers()` fetches every layer and table of the service in a single request. That request already carries each layer's metadata, so calling `name()`, `fields()` and the other getters on them costs nothing extra.

`layer(n)` doesn't send a request. Calling it twice with the same id gives back the same layer, so its metadata is fetched only once. To get from a layer back to its service, use `layer.service`.

### Layer metadata

```python
fields = await layer.fields()
print(fields.names)  # list of field name strings

objectid = await layer.objectid_field()
geometry_type = await layer.geometry_type()  # None for a table
crs = await layer.crs()
```

#### Time zones

Date values are UTC instants wherever archibald returns them. To show them in the zone the layer stores them in, use `time_zone()`:

```python
zone = await layer.time_zone("EventDate")  # e.g. ZoneInfo("America/Denver")
df = (await layer.query()).to_frame(parse_dtypes=True)
df["EventDate"] = df["EventDate"].dt.tz_convert(zone)
```

`time_zone()` reads the layer's `dateFieldsTimeReference`. It returns a `zoneinfo.ZoneInfo`, or a fixed `datetime.timezone` when daylight saving is off and the offset isn't whole hours. It returns UTC when the layer names no zone, and `None` when the layer says its dates are in an unknown zone. Without a field, it gives the layer's zone.

Editor-tracking date fields can have a zone of their own. `edit_fields_info()` names the editor-tracking fields and that zone, or returns `None` when editor tracking is off:

```python
info = await layer.edit_fields_info()
if info:
    print(info.creation_date_field, info.edit_date_field, info.time_zone)
```

`time_zone("created_date")` already uses that zone for those two fields.

### Inspecting fields

`layer.fields()` returns a `FieldsResult`: a container holding the full ESRI field definitions for the layer. It provides name lists, type metadata, and coded-value domain information, and can be filtered down to a subset or converted to a DataFrame for inspection:

```python
fields = await layer.fields()

# All field names in definition order
print(fields.names)

# Filter to editable integer fields
subset = fields.filter(types=["esriFieldTypeInteger"], editable=True)

# Full schema as a DataFrame (one row per field, columns: name, type, alias, length, …)
schema_df = fields.to_frame()
```

Date fields that keep milliseconds have `"precision": 1` in their definition (a `precision` column in `to_frame()`); a Date field without it stores whole seconds. See [Date and time fields](#date-and-time-fields). Only `layer.fields()` has this key: query results leave it out.

`FieldsResult` also appears at `result.fields` on every `QueryResult`, where it is pre-filtered to only the fields that were returned by that query.

### Older classes

`FeatureService`, `MapService`, `FeatureLayer`, `MapLayer` and `BaseLayer` are the 1.x classes. They keep their 1.x behavior, but building or subclassing one, or importing `BaseLayer`, emits a `DeprecationWarning`, and they will be removed in 2.0:

| 1.x | Now |
|---|---|
| `FeatureService(client, path)`, `MapService(client, path)` | `Service(client, url)` |
| `FeatureLayer(client=client, service_path=path, layer_id=0)` | `Service(client, url).layer(0)` |
| `query(where, out_fields)` with positional arguments | everything after the first argument by keyword |
| Raw ESRI parameters such as `query(resultType="tile")` | not accepted; [open an issue](https://github.com/cityofboulder/archibald/issues) for one you need |
| `units="esriSRUnit_Meter"` | `units="meters"` |
| `supports_*` accessors | `query_capabilities()`, `edit_capabilities()`, `attachment_capabilities()` |

A layer isn't a service: `isinstance(layer, FeatureService)` is False.

---

## Querying

Each kind of answer the ESRI `/query` endpoint can give has its own layer method:

| Method | Returns | Use it for |
|---|---|---|
| `query()` | `QueryResult` | Features: attributes and geometry |
| `count()` | `int` | The number of matching features |
| `ids()` | `list[int]` | The matching object IDs, ascending |
| `extent()` | `ExtentResult` | The bounding box of the matching features |
| `distinct()` | `QueryResult` | The unique value combinations of some fields |
| `statistics()` | `StatisticsResult` | Aggregates (count, sum, avg, percentiles, ...), optionally grouped |

All six take the same filter parameters, described in [Filtering](#filtering), so a filter written for one works with any of them:

```python
where = "status = 'open'"

n = await layer.count(where)
oids = await layer.ids(where)
result = await layer.query(where, out_fields=["name", "status"])
```

The first argument is positional (`where` for `query()`, `count()`, `ids()` and `extent()`; the fields for `distinct()`; the statistics for `statistics()`). Every other argument is keyword-only.

Parameters are validated against the layer before the request is sent. A bad field name, a malformed date literal or an impossible spatial relationship raises `InvalidParameterError`, and a layer that doesn't advertise the capability a call needs raises `LayerCapabilityError`, instead of the server's generic 400.

### Checking capabilities

`query_capabilities()` returns a `QueryCapabilities` with one field per flag the layer advertises, such as `statistics`, `distinct`, `returning_query_extent` and `spatial_relationships`. It reads the layer's cached metadata, so it costs no extra request.

```python
caps = await layer.query_capabilities()
print(caps)

if caps.statistics:
    ...
```

### Filtering

| Argument | ESRI REST parameter | Default |
|---|---|---|
| `where` | `where` | `"1=1"` (every feature) |
| `geometry` | `geometry`, `geometryType` | none |
| `in_sr` | `inSR` | the layer's spatial reference |
| `spatial_rel` | `spatialRel` | `"intersects"` |
| `relation_param` | `relationParam` | none |
| `distance` | `distance` | none |
| `units` | `units` | none |

#### Attribute filters

`where` is a SQL WHERE clause. Date and time fields must be compared to a typed literal (`DATE '2024-01-01'`, `TIMESTAMP '2024-01-01 08:00:00'`); a bare string compared to a date field raises before the request is sent.

```python
result = await layer.query("status = 'open' AND created >= DATE '2024-01-01'")
```

#### Spatial filters

`geometry` accepts a shapely geometry, an ESRI JSON dict, or a string of ESRI JSON or simple syntax (`"x,y"` for a point, `"xmin,ymin,xmax,ymax"` for an envelope). Its geometry type is inferred, so there's nothing else to set.

`in_sr` is the spatial reference of `geometry`, as a WKID or WKT. It's required for a shapely geometry, which carries none of its own. For a dict, either pass `in_sr` or embed a `spatialReference`, not both. Without either, the server assumes the layer's spatial reference.

```python
from shapely.geometry import Point, box

# Features intersecting a bounding box given in WGS 84
result = await layer.query(geometry=box(-105.3, 39.9, -105.1, 40.1), in_sr=4326)

# The same box in simple syntax
result = await layer.query(geometry="-105.3,39.9,-105.1,40.1", in_sr=4326)
```

`spatial_rel` sets the relationship between your `geometry` and each feature. It reads with your geometry first, as in "my geometry is *within* the feature":

- `spatial_rel="contains"` returns features inside your geometry: the addresses inside a district polygon.
- `spatial_rel="within"` returns features your geometry is inside: the parcel that contains an address point.

The values are `intersects` (the default), `contains`, `crosses`, `disjoint`, `envelope_intersects`, `index_intersects`, `overlaps`, `touches`, `within` and `relation`. A relationship that can never match between the two shape types (`contains` with a point geometry on a polygon layer, for example) raises before the request is sent.

`"relation"` takes a 9-character [DE-9IM](https://en.wikipedia.org/wiki/DE-9IM) pattern in `relation_param`, for relationships the named values don't cover. Each character constrains how one part of your geometry (interior, boundary, exterior) meets one part of the feature's: `T` (they intersect), `F` (they don't), `*` (anything), or `0`, `1`, `2` (they intersect in a point, a line or an area).

```python
# Features whose interior intersects the query box's interior
n = await layer.count(
    geometry=box(-105.3, 39.9, -105.1, 40.1),
    in_sr=4326,
    spatial_rel="relation",
    relation_param="T********",
)
```

> **ArcGIS Online:** hosted layers honor `spatial_rel="relation"` and `"disjoint"` only in `count()`. The other methods fail on them with a 400.

`distance` and `units` buffer `geometry` before filtering, and must be given together. `units` is one of `feet`, `meters`, `kilometers`, `miles`, `nautical_miles` and `us_nautical_miles`. Layers that don't advertise `supportsQueryWithDistance` raise `LayerCapabilityError`.

```python
# Features within 50 meters of a point
result = await layer.query(
    geometry=Point(-105.27, 40.01), in_sr=4326, distance=50, units="meters"
)
```

### Features: `query()`

`layer.query()` returns the matching features. Results are paginated automatically when they exceed the layer's `maxRecordCount`. Paging works from one snapshot of the matching object IDs, so features edited while the query runs aren't skipped or returned twice.

| Argument | ESRI REST parameter | Default |
|---|---|---|
| `out_fields` | `outFields` | all fields |
| `return_geometry` | `returnGeometry` | `True` |
| `out_sr` | `outSR` | the layer's spatial reference |
| `order_by` | `orderByFields` | the object ID field, ascending |
| `result_offset` | `resultOffset` | none |
| `result_record_count` | `resultRecordCount` | none |
| `apply_coded_values` | — | `False` |

Plus the [filter parameters](#filtering).

The response format (`f`) is managed by archibald: `geojson` when `return_geometry=True`, for reliable geometry decoding, and `json` otherwise.

#### Select specific fields

```python
result = await layer.query("1=1", out_fields=["object_id", "name", "status"])
```

`out_fields` takes a list or a comma-separated string. Field names are checked against the layer schema (case-sensitive), and an unknown name raises `InvalidParameterError`.

#### Geometry control

```python
# Omit geometry (faster for attribute-only analysis)
result = await layer.query("1=1", return_geometry=False)

# Reproject to WGS 84
result = await layer.query("1=1", out_sr=4326)
```

When the layer's spatial reference is WKT-only or undeclared, `out_sr` defaults to 4326.

#### Sorting

```python
result = await layer.query("1=1", order_by=["status", "created DESC"])
```

`order_by` takes `"FIELD"` or `"FIELD ASC|DESC"` entries, as a list or a comma-separated string. Without it, features are ordered by the object ID field so that pagination is deterministic.

#### Windows

`result_offset` and `result_record_count` define a window of the ordered results. Pagination fills that window and stops, rather than fetching the whole result set:

```python
# The first feature only, in a single request
result = await layer.query("1=1", result_record_count=1)

# Every matching feature from position 500 onward
result = await layer.query("1=1", result_offset=500)

# 5,000 features starting at position 500, even past maxRecordCount
result = await layer.query("1=1", result_offset=500, result_record_count=5000)
```

#### Converting results

`layer.query()` returns a `QueryResult`: a lightweight container holding the raw features and field metadata. Call `.to_frame()` or `.to_geodataframe()` on it to get a usable DataFrame:

```python
# Attributes only as a pandas DataFrame
df = result.to_frame()

# Attributes + geometry as a geopandas GeoDataFrame
gdf = result.to_geodataframe()

# Parse ESRI field types to pandas types (table below)
df = result.to_frame(parse_dtypes=True)
```

With `parse_dtypes=True`, each field type becomes:

| Field type | pandas type |
|---|---|
| SmallInteger, Integer, BigInteger, OID | `Int16`, `Int32`, `Int64`, `Int64` (nullable) |
| Single, Double | `float32`, `float64` |
| Date | `datetime64[ms, UTC]` |
| DateOnly | `datetime64[ms]`, midnight, no time zone |
| TimeOnly | `datetime.time` objects |
| TimestampOffset | `Timestamp` objects, each with its own UTC offset |
| String, GUID, GlobalID, XML | `str` |

Nulls are `NaT` in datetime columns and `None` in TimeOnly and TimestampOffset columns. A TimestampOffset column keeps each value's own offset, so writing it back stores the same values. Because the offsets can differ, it's an object column of `Timestamp`s, so the `.dt` accessor isn't available.

#### Coded-value domain translation

ESRI services often store numeric codes in fields that map to human-readable labels via a coded-value domain. Pass `apply_coded_values=True` to translate those codes automatically on conversion:

```python
result = await layer.query("1=1", apply_coded_values=True)
df = result.to_frame()  # domain codes replaced with labels
```

**What happens to each value:**

| Value | Outcome |
|---|---|
| Code present in the domain | Replaced with its label (e.g. `1` → `"Active"`) |
| `None` / null | Preserved as `None` — never translated |
| Code absent from the domain | Passed through unchanged as the original code value |
| Field has no domain at all | Column left unchanged |

The pass-through behavior for unmapped codes is intentional — archibald never silently drops data. However, if a column contains a mix of successfully translated values *and* unmapped codes, the result will be a mixed-type column (e.g., some `str` labels alongside raw `int` codes). A `UserWarning` is emitted in that case to flag the inconsistency; a column where *all* non-null values are unmapped stays uniform and produces no warning.

`apply_coded_values=True` also parses every column's type, as `parse_dtypes=True` does, whenever any returned field has a coded-value domain: codes have to be typed to match the domain's (integer `1`, not string `"1"`).

`distinct()` and `statistics()` take `apply_coded_values` too.

### Counts and IDs: `count()` and `ids()`

```python
n = await layer.count("status = 'open'")         # 42
oids = await layer.ids("status = 'open'")        # [3, 7, 12, ...]
```

`count()` returns the number of matching features. `ids()` returns their object IDs in ascending order, or an empty list when nothing matches. Servers return the full ID list in one request, so `ids()` never pages. ArcGIS's FeatureServer docs cap that list at 1 million IDs; if the server flags it as truncated, `ids()` raises `TruncatedResponseError` rather than return a partial list.

Both take only the [filter parameters](#filtering). They're much cheaper than `query()` when you don't need the features themselves.

### Extent: `extent()`

```python
ext = await layer.extent("status = 'open'", out_sr=4326)

ext.xmin, ext.ymin, ext.xmax, ext.ymax  # bounds
ext.crs                                 # 4326
ext.count                               # matching features (see below)
polygon = ext.to_shapely()              # the box as a shapely Polygon
```

`extent()` returns an `ExtentResult`: the bounding box of the matching features, its spatial reference, and a `count`. On ArcGIS Enterprise, `count` covers only features with geometry, so on a layer with null geometries it can be less than `count()`. ArcGIS Online counts every matching feature, and with `where="1=1"` it can return a cached layer extent that's looser than the features' bounds. When nothing matches, the bounds are `None`, `count` is 0 and `to_shapely()` returns an empty polygon.

`out_sr` sets the extent's spatial reference (WKID or WKT); it defaults to the layer's. Tables, and layers that don't advertise `supportsReturningQueryExtent`, raise `LayerCapabilityError`.

### Distinct values: `distinct()`

```python
result = await layer.distinct(["status", "district"], where="created >= DATE '2024-01-01'")
df = result.to_frame()
```

`distinct()` returns the unique combinations of values in the named fields among the matching features, as an attribute-only `QueryResult` ordered by those fields. It never returns geometry. `"*"` and the object ID field are rejected, since they're unique on every row.

When there are more combinations than the layer's `maxRecordCount`, `distinct()` pages through them on layers that advertise `supportsPaginationOnAggregatedQueries` (such as ArcGIS Online hosted layers). On other layers, which includes most ArcGIS Enterprise layers, it raises `TruncatedResponseError` rather than returning truncated results.

### Statistics: `statistics()`

`statistics()` follows pandas named aggregation: a dict of output name → `(field, statistic)`. Each output name becomes a column.

```python
result = await layer.statistics(
    {
        "n": ("OBJECTID", "count"),
        "total_value": ("VALUE", "sum"),
        "avg_value": ("VALUE", "avg"),
        "first_seen": ("CREATED", "min"),
    },
    where="status = 'open'",
)
df = result.to_frame(parse_dtypes=True)
```

The statistics are `count`, `sum`, `avg`, `min`, `max`, `stddev` and `var`. `avg`, `stddev`, `sum` and `var` need a numeric field. `min` and `max` keep the source field's type, so dates and strings decode correctly with `parse_dtypes=True`.

Date values (`min`, `max`, `percentile_discrete` and group-by values) come back as UTC instants, like `query()`'s, even on layers that store dates in another zone. See [Time zones](#time-zones).

#### Percentiles

A percentile adds a value in [0, 1] and, optionally, an order (`"asc"`, the default, or `"desc"`):

```python
result = await layer.statistics(
    {
        "p25": ("VALUE", "percentile_continuous", 0.25),
        "p90_desc": ("VALUE", "percentile_discrete", 0.9, "desc"),
    }
)
```

`percentile_continuous` interpolates between values and needs a numeric field. `percentile_discrete` returns a value from the data and keeps the source field's type. Layers that don't advertise `supportsPercentileStatistics` raise `LayerCapabilityError`.

#### Aliases

`mean` is `avg`, and `median` is `percentile_discrete` at 0.5. Neither alias takes a value or an order: `{"med": ("VALUE", "median")}`. Because `median` is a percentile, it needs `supportsPercentileStatistics` and can't be combined with `having`. On an even number of rows, it returns the lower of the two middle values. To get the upper one, use `("VALUE", "percentile_discrete", 0.5, "desc")`.

#### Grouping

`group_by` computes one row per group, ordered by the group-by fields. `having` filters the groups, written against the source fields rather than the output names:

```python
result = await layer.statistics(
    {"n": ("OBJECTID", "count"), "total_value": ("VALUE", "sum")},
    group_by=["district", "status"],
    having="COUNT(OBJECTID) > 10",
    apply_coded_values=True,
)
```

`having` needs `group_by`, can't be combined with percentiles, and needs a layer that advertises `supportsHavingClause`. `apply_coded_values=True` decodes the group-by fields' domains.

As with `distinct()`, more groups than the layer's `maxRecordCount` page on layers that support it and raise `TruncatedResponseError` on the rest.

#### The result

`StatisticsResult` holds `rows` (a list of dicts) and `fields` (a `FieldsResult`). `to_frame()` puts the group-by columns first, then the outputs in the order requested, the same on every server. On joined ArcGIS Enterprise layers, qualified group-by fields come back under the names you passed.

`query_capabilities()` reports what the layer supports here in its `statistics`, `having_clause` and `percentile_statistics` fields.

---

## Editing

Editing works on any layer that advertises the `Editing` capability, usually a FeatureServer layer. All editing methods accept a standard pandas `DataFrame` or geopandas `GeoDataFrame`. There is no need to construct ESRI JSON feature dicts by hand.

`edit_capabilities()` returns an `EditCapabilities` with what the layer allows: `apply_edits`, `update`, `rollback_on_failure` and `async_apply_edits`. Editing a layer that doesn't advertise `Editing` raises `LayerCapabilityError`.

### What happens automatically

Before any data reaches the API, archibald runs a serialization pipeline on your DataFrame:

1. **Field selection** — only fields the service marks as editable are included. Any DataFrame column that doesn't map to an editable field is dropped, and a `UserWarning` is emitted so you know what was excluded. For updates, the OBJECTID column is always carried through regardless of editability.
2. **Type coercion** — pandas types are converted to ESRI JSON-compatible values automatically:
    - Date and time fields → see [Date and time fields](#date-and-time-fields)
    - Nullable integers (`Int16`, `Int32`, `Int64`) → Python `int`; `pd.NA` → `null`
    - `float` → `NaN` becomes `null`
    - Strings → truncated to the field's defined `length` if one is set on the service, with a warning
3. **Geometry serialization** — if you pass a `GeoDataFrame`, each row's geometry is converted to ESRI JSON automatically. Null geometries are omitted from the feature dict rather than sent as null.
4. **Automatic batching** — large payloads are split into batches of about 1.8 MB each, which are POSTed concurrently, so you can write large DataFrames without worrying about request size limits. See [Batching and server-side async](#batching-and-server-side-async) to change the batch size or how batches are processed.

#### Date and time fields

Each value in a date or time column is converted on its own, so one column can mix datetimes, dates and strings, and values with different UTC offsets.

| Field type | Accepts | Sends |
|---|---|---|
| Date | datetimes (`datetime64` columns, `datetime`, `Timestamp`), `date`, ISO 8601 strings, epoch milliseconds | integer milliseconds since the UTC epoch |
| DateOnly | `date`, datetimes (their own local date), ISO date or datetime strings | `"2024-03-05"` |
| TimeOnly | `time`, datetimes (converted to UTC if they have an offset), `"HH:MM[:SS[.fff]]"`, ISO datetime strings | `"10:30:00"`, plus `.fff` when there are milliseconds |
| TimestampOffset | tz-aware datetimes, ISO strings with an offset or `Z` | `"2024-03-05T10:00:30-07:00"`, with the value's own offset |

- **Values without a time zone** in a Date field are read as UTC, with a warning. If they're local times, localize them first: `df["closed"] = df["closed"].dt.tz_localize("America/Denver")`. A `date` is midnight UTC. In a TimestampOffset field, a value without an offset is sent as null with a warning: the server would otherwise record an offset you never gave.
- **Numbers** in a Date field are read as epoch milliseconds, the form `to_frame()` returns without `parse_dtypes=True`. Epoch seconds aren't detected; multiply them by 1000 first. Numbers in a column that also holds strings or datetimes, and numeric strings such as `"1709671530000"`, are sent as null with a warning.
- **Strings that aren't ISO 8601**, such as `"03/05/2024"`, are still converted in a Date field by guessing their format, with a `FutureWarning`; 2.0 won't convert them. The guess can be wrong: `"05/03/2024"` is read as May 3. Convert them first with the format you mean: `df["closed"] = pd.to_datetime(df["closed"], format="%d/%m/%Y")`.
- **Precision:** values are sent to the millisecond; finer digits are dropped. Date fields store milliseconds only when the layer's field definition shows `"precision": 1` (high-precision dates); others, and TimeOnly fields on ArcGIS Enterprise, store the nearest second, so a time of 23:59:59.5 or later becomes midnight: the next day's in a Date field, `00:00:00` in a TimeOnly field. TimestampOffset keeps milliseconds.
- Other values that can't be converted are sent as null, with a warning that shows examples.

### Append

Add all rows in a DataFrame as new features. OBJECTIDs are excluded and the service assigns them after upload:

```python
edits = await layer.append(df)

new_oids = [add.object_id for add in edits.add_results]
```

### Upsert

Insert rows that don't exist yet in the layer and update rows that do, matched by one or more key fields:

```python
edits = await layer.upsert(df, key_fields=["service_request_id"])
```

`upsert` reads only the features whose key could match a row of `df`, so a small upsert costs one lookup request however large the layer is. A large `df` is looked up in batches of up to 1,000 values, sent together: 1,000 rows for a one-field key, fewer with several key fields or a Date key.

### Sync

Full reconciliation: add missing rows, update changed rows, and delete rows that no longer appear in `df`:

```python
edits = await layer.sync(df, key_fields=["service_request_id"])
```

`sync` reads every feature's OBJECTID and key fields, since it needs the features `df` no longer has. A feature with a null key matches no row, so `sync` deletes it.

### Key fields

`key_fields` names the columns that together identify a feature, in `upsert` and `sync`.

- **Types:** key fields must be SmallInteger, Integer, BigInteger, OID, String, GUID, GlobalID, DateOnly or Date fields. Others, such as Double or TimestampOffset, raise `InvalidParameterError`.
- **Matching:** keys on both sides are converted as the write sends them, so keys written differently still match: `5` and `"5"`, a GUID in any case with or without braces, a datetime and the epoch milliseconds the layer returns. Date keys are compared to the second, or to the millisecond when the field shows `"precision": 1`. With `apply_coded_values=True`, domain names in key columns are translated to codes first.
- **Refused keys:** before anything is written, `InvalidParameterError` lists every key that can't find its feature again, with up to 5 examples of each problem:
    - a null key;
    - a value that can't be converted to the field's type, an Integer with a fractional part, a String longer than the field, or a Date string that isn't ISO 8601;
    - two rows with the same key once converted;
    - a row whose key matches more than one feature. The message lists the features' OBJECTIDs: remove the extras, which earlier upserts may have added, then run again. Features sharing a key that no row matches are left alone by `upsert` and deleted by `sync`.
- **Keys you can't write:** OBJECTID, GlobalID and fields that aren't editable can be keys, but every row must match a feature. A new row's key wouldn't be written, so the row would be added again on every run; unmatched rows raise `InvalidParameterError` instead.

### Skipping unchanged rows

By default, `upsert` and `sync` send every row that matches a feature as an update, whether it changed or not. If you store a hash of each row's contents on the layer, pass its field as `hash_field` and only the rows whose hash differs are sent:

```python
import hashlib

columns = ["status", "description", "closed_date"]
df["row_hash"] = df[columns].apply(
    lambda row: hashlib.md5(row.to_json(date_format="iso").encode()).hexdigest(),
    axis=1,
)

edits = await layer.upsert(df, key_fields=["service_request_id"], hash_field="row_hash")
```

- **You compute the hash.** archibald compares it and writes it with each added or updated row, but never computes it. Only the columns you hash count as changes: a row whose geometry or another unhashed column changed is skipped. Include them in the hash if they matter.
- **Field:** `hash_field` must be an editable String field of the layer, long enough for your hashes (32 characters for an MD5 hex digest), and not one of `key_fields`. Otherwise `InvalidParameterError` is raised before anything is read or written. Hashes are compared as the write sends them, so `123` and `"123"` are equal.
- **Nulls:** a row is updated when its hash is null or its feature's is. A null on the layer, as on features written before you added the field, is filled in by the update.
- **Adds and deletes** are unchanged: new rows are always added, and `sync` still deletes the features `df` no longer has.

When every row is unchanged, no edit request is sent. The result has no field for skipped rows; count them from its lengths:

```python
unchanged = len(df) - len(edits.add_results) - len(edits.update_results)
```

### Fine-grained control

Use `apply_edits()` directly when you need explicit control over which rows are added, updated, or deleted. Deletes can be a list of OBJECTID integers, a `Series`, or a full `DataFrame` with an OBJECTID column:

```python
edits = await layer.apply_edits(
    adds=rows_to_add,
    updates=rows_to_update,
    deletes=ids_to_delete,
    rollback_on_failure=False,
)
```

By default (`rollback_on_failure=True`, matching ESRI), a batch is applied only if every edit in it succeeds; otherwise the whole batch is rolled back. Pass `rollback_on_failure=False` to apply the edits that succeed and report the rest as per-item failures (see [Checking for failures](#checking-for-failures)). Rollback is per batch: when a large edit is split into several requests, a failed batch does not undo batches that already succeeded. Layers that don't advertise `supportsRollbackOnFailureParameter` always roll back, and requesting `False` on one emits a warning.

### Batching and server-side async

`apply_edits()`, `append()`, `upsert()`, and `sync()` all accept three batching options:

- `max_batch_bytes`: the approximate size limit for each request, from 1 byte up to 6 MB. Defaults to 1.8 MB. Smaller batches finish faster, and less is at stake when one fails.
- `use_server_async`: whether each batch is submitted as a server-side async job that archibald polls until it finishes.
    - `None` (the default) uses async only when the edit spans more than one batch and the layer advertises `supportsAsyncApplyEdits`.
    - `True` uses async for every batch. On a layer without async support, it emits a warning and sends the batches synchronously instead.
    - `False` always sends batches synchronously.
- `poll_timeout`: how many seconds to wait for each async job. It has no effect on synchronous batches.

```python
edits = await layer.append(df, use_server_async=False, max_batch_bytes=500_000)
```

The two modes fail differently:

- **Synchronous** batches give a definite answer whenever the server responds. With rollback on, an error response means nothing in that batch was applied, so it's safe to retry. If a slow batch hits the request timeout, though, the outcome is unknown and there's nothing to check later.
- **Async** jobs ride out slow commits, and a failed batch carries a `status_url` you can check later. A job the server marks as failed is always reported as `outcome_unknown`.

To set defaults for everything that uses a client, pass the same options to `Client`. Any value passed to an individual call takes precedence:

```python
client = arc.Client(auth, use_server_async=False, max_batch_bytes=1_000_000)
```

An out-of-range `max_batch_bytes` raises `ConfigurationError` from `Client` and `InvalidParameterError` from an individual call.

### Round-trip domain translation

Because `apply_coded_values` works in both directions, archibald supports a clean read-modify-write workflow without ever touching raw domain codes:

```python
# 1. Query with labels — domain codes are expanded to human-readable strings
result = await layer.query(where="1=1", apply_coded_values=True)
df = result.to_frame()

# 2. Work with readable values
df.loc[df["status"] == "Pending", "status"] = "Active"

# 3. Write back — labels are translated back to codes before the request is sent
edits = await layer.append(df, apply_coded_values=True)
```

Unmapped values follow the same pass-through rules as on the read side — a value absent from the domain is sent as-is.

### Checking for failures

ESRI's `applyEdits` endpoint can return HTTP 200 while still reporting per-feature failures in the response body. Always check `has_failures` before assuming success:

```python
if edits.has_failures:
    print("Failed adds:", edits.failed_adds)
    print("Failed updates:", edits.failed_updates)
    print("Failed deletes:", edits.failed_deletes)
```

Each item in those lists is an `EditResultItem` with `object_id`, `success`, and `error` attributes.

A batch that fails as a whole doesn't raise and doesn't stop the other batches. That covers a rolled-back batch, a timeout or connection error, an HTTP error status, and an async job that fails or never finishes. Instead, every edit in that batch comes back as a `success=False` item, in input order:

- If the server rejected the batch (for example "Unable to complete operation." when a batch is rolled back), `error` is the server's error dict.
- Otherwise `error` describes the exception. It has `code`, `description`, `exception` (the exception class name) and `outcome_unknown`. `outcome_unknown` is `True` when the server may have applied the edits anyway, such as after a read timeout, a 5xx, or an async job that failed or timed out.
- Items from an async batch also carry `status_url`, the job's status endpoint, so you can check on it later.

```python
for item in edits.failed_adds:
    if item.error.get("outcome_unknown"):
        print("May have been applied; check before retrying:", item.error)
```

Failed adds have `object_id` -1, since no feature was created. Results for adds line up with your input rows only by position. Retrying an add whose outcome is unknown can create a duplicate feature. Retrying an update or delete can't create a duplicate, since it targets an existing OBJECTID.

#### Matching results to your rows

`to_frame()` returns one row per edit: the input row it came from, followed by `_edit_`-prefixed columns describing the result.

```python
review = edits.filter(statuses=["failed", "unknown"]).to_frame()
```

Each edit has one of three statuses:

- `"succeeded"`: the server applied it.
- `"failed"`: the server rejected it, or the batch failed in a way that means it wasn't applied. Safe to retry.
- `"unknown"`: the request failed after it may have reached the server (`error["outcome_unknown"]` is `True`). Check the layer before retrying an add.

The metadata columns are `_edit_kind` (`"adds"`, `"updates"`, or `"deletes"`), `_edit_status`, `_edit_object_id` (-1 for a failed add), `_edit_global_id`, and the error dict flattened into `_edit_error_*` columns such as `_edit_error_code` and `_edit_error_description`. Pass `metadata_prefix=` to use a different prefix, or `include_metadata=False` to get only the input rows.

Rows come out in adds, updates, deletes order and keep their original index, even if it has duplicate labels. What the input row holds depends on the call:

- `append(df)`: rows of `df`.
- `upsert(df)` and `sync(df)`: rows of `df`, new rows first, then rows that matched an existing feature (with its OBJECTID added). `sync` deletes are the layer's existing features, with their OBJECTID and key fields.
- `apply_edits(adds=..., updates=..., deletes=...)`: rows of each frame you passed. Deletes given as a list or Series of OBJECTIDs appear as a one-column OBJECTID frame.

A GeoDataFrame input gives a GeoDataFrame back; rows without geometry, such as deletes, get null geometry. `filter(kinds=, statuses=)` accepts a single value or a list for each.

To retry the adds the server rejected:

```python
rejected = edits.filter(kinds="adds", statuses="failed").to_frame(include_metadata=False)
retry = await layer.append(rejected)
```

For a table of results without input rows, use `to_frame(include_input=False)`. Its columns are the same metadata without the prefix, plus `position`, the row's position in its input frame.

---

## Attachments

Any layer with attachments can query them. Adding, updating and deleting them also needs a layer that allows [editing](#editing).

### Checking capabilities

Before working with attachments, confirm the layer supports them with `attachment_capabilities()`:

```python
caps = await layer.attachment_capabilities()

if caps.enabled:
    # the layer has attachments to add, update or delete
    ...

if caps.query:
    # safe to call layer.query_attachments()
    ...
```

`caps.query_count_only` and `caps.query_order_by_fields` cover `return_count_only` and `order_by_fields`. Updating attachments also needs `(await layer.edit_capabilities()).update`.

All attachment edit operations check against these properties before attempting the edits and fail loudly if the layer does not support the requested operations.

### Attachment schema

Layers with attachment support expose additional schema metadata:

```python
# Fields available on each attachment (ATT_NAME, DATA_SIZE, CONTENT_TYPE, etc.)
fields = await layer.attachment_fields()
print(fields.names)

# Crosswalk mapping camelCase response properties to ESRI attachment-table field names
props = await layer.attachment_properties()
```

### Querying attachments

Use `layer.query_attachments()` to retrieve attachment metadata. At least one feature selector — `object_ids`, `global_ids`, or `definition_expression` — is required. `object_ids` and `global_ids` are mutually exclusive.

```python
result = await layer.query_attachments(object_ids=[1, 2, 3])

# One row per attachment; parentObjectId propagated onto every row
df = result.to_frame()

# Rename columns from camelCase properties to ESRI attachment-table field names
df = result.to_frame(use_field_names=True)
```

#### Filtering attachments

```python
# Only JPEG attachments larger than 50 KB
result = await layer.query_attachments(
    object_ids=[1, 2, 3],
    attachment_types=["image/jpeg"],
    size=(51200,),          # minimum size in bytes; (min, max) for a range
)

# Paginate through a large result set
result = await layer.query_attachments(
    definition_expression="status = 'open'",
    result_offset=100,
    result_record_count=50,
)
```

#### Counting attachments

```python
# Return per-feature counts rather than full attachment rows
result = await layer.query_attachments(
    object_ids=[1, 2, 3],
    return_count_only=True,
)
count_df = result.to_frame()  # one row per feature with a count column
```

#### Including URLs and metadata

```python
result = await layer.query_attachments(
    object_ids=[1],
    return_url=True,       # include download URLs
    return_metadata=True,  # include EXIF metadata when available
)
```

### Adding attachments

`add_attachments()` uploads files concurrently. Each file can be a `Path`, an open binary file object, or raw `bytes`. Three calling modes are supported:

```python
# Single — one file to one feature
result = await layer.add_attachments(
    object_ids=42,
    files=Path("photo.jpg"),
)

# Fan-out — multiple files to the same feature
result = await layer.add_attachments(
    object_ids=42,
    files=[Path("photo1.jpg"), Path("photo2.jpg"), Path("doc.pdf")],
)

# Multi — one file per feature, pairwise
result = await layer.add_attachments(
    object_ids=[42, 43, 44],
    files=[Path("a.jpg"), Path("b.jpg"), Path("c.pdf")],
)
```

Object IDs may repeat in multi mode to attach several files to the same feature:

```python
result = await layer.add_attachments(
    object_ids=[42, 42, 43],
    files=[Path("front.jpg"), Path("back.jpg"), Path("report.pdf")],
)
```

For raw `bytes`, supply an explicit filename so the MIME type can be resolved:

```python
result = await layer.add_attachments(
    object_ids=42,
    files=image_bytes,
    filenames="capture.png",
)
```

#### Supported file types

ESRI only accepts a fixed set of attachment formats; see the [ESRI attachment glossary](https://developers.arcgis.com/documentation/glossary/attachment/) for the current list. `archibald` does not validate file types itself. The server decides, and a file it rejects is reported in the result rather than raised (see [Checking for failures](#checking-for-failures_1)), so one unsupported file never aborts the other uploads in the same call.

### Updating attachments

`update_attachments()` replaces the file of an existing attachment identified by its attachment ID. The calling modes mirror `add_attachments()`, with an added `attachment_ids` argument:

```python
# Single — replace one attachment
result = await layer.update_attachments(
    object_ids=42,
    attachment_ids=101,
    files=Path("revised.pdf"),
)

# Fan-out — replace multiple attachments on the same feature
result = await layer.update_attachments(
    object_ids=42,
    attachment_ids=[101, 102],
    files=[Path("revised_1.pdf"), Path("revised_2.pdf")],
)

# Multi — replace one attachment per feature
result = await layer.update_attachments(
    object_ids=[42, 43],
    attachment_ids=[101, 201],
    files=[Path("new_a.jpg"), Path("new_b.jpg")],
)
```

### Deleting attachments

`delete_attachments()` groups pairs by OBJECTID and fires one batched request per unique feature:

```python
# Single — delete one attachment
result = await layer.delete_attachments(object_ids=42, attachment_ids=101)

# Fan-out — delete multiple attachments from the same feature
result = await layer.delete_attachments(
    object_ids=42,
    attachment_ids=[101, 102, 103],
)

# Multi — delete one attachment per feature
result = await layer.delete_attachments(
    object_ids=[42, 43, 44],
    attachment_ids=[101, 201, 301],
)
```

### Checking for failures

`add_attachments()`, `update_attachments()`, and `delete_attachments()` all return an `AttachmentsResult`. Like `ApplyEditsResult`, the server can return HTTP 200 while still reporting per-attachment failures:

```python
if result.has_failures:
    for item in result.failed:
        print(f"Attachment {item.object_id} failed: {item.error}")

# Inspect all results as a DataFrame
df = result.to_frame()
# Columns: object_id, global_id, success, plus error_* columns for failed rows
```

All three methods record per-item failures as `success=False` items instead of raising an exception. That covers requests ESRI rejects outright, such as a file with an unsupported type, and failures that never produced an ESRI response: an unreadable local file, a timeout or connection error, an HTTP error status, or a malformed response. Results are always one per input, in input order, so a failure lines up with the input that caused it:

```python
files = [Path("a.jpg"), Path("macro.exe"), Path("c.pdf")]
result = await layer.add_attachments(object_ids=[42, 43, 44], files=files)

for path, item in zip(files, result.results):
    if not item.success:
        print(f"{path} rejected: {item.error}")
```

Failed items differ from normal results in a few ways:

- For `add_attachments()` and `update_attachments()`, `object_id` is `-1`, because no attachment was created or identified. For `delete_attachments()`, `object_id` is the attachment ID, as it is for every delete result.
- When ESRI rejected the request, `error` is the server's raw error dict, which uses a `message` key (`{"code": 403, "message": "..."}`). Per-attachment failures that ESRI reports inside a normal response use `description` instead, so `to_frame()` has `error_message` or `error_description` columns respectively.
- When the failure did not come from an ESRI error dict, `error` has `code` (`-1` unless the exception carried one), `description`, `exception` (the exception class name), and `outcome_unknown`. Read the flag with `item.error.get("outcome_unknown")`, because ESRI error dicts do not have the key.

`outcome_unknown` is `True` when the request may have reached the server before it failed (a timeout or dropped connection after connecting, a 5xx status, or a response that could not be parsed). The change may then have been applied even though the item reports `success=False`:

- `add_attachments()`: retrying could create a duplicate attachment, so check the feature's attachments first.
- `update_attachments()`: retrying is safe.
- `delete_attachments()`: retrying is safe, but the attachment may already be gone, so a retry can report it as not found.

It is `False` for failures that happened before the request was sent (an unreadable file, a connection failure) and for 4xx statuses.

Always check `has_failures`. A `try/except arc.AuthorizationError` around any of these methods will no longer fire for a single failed item. Problems with the layer itself still raise before any request is sent: bad authentication, a missing layer, a layer without attachment support, and invalid arguments. The first call on a layer fetches its metadata, which is where most of these surface. A failure that begins after that, such as a token that cannot be refreshed, shows up as every remaining item failed.

---

## Error handling

### ESRI errors

`ArcGISError` is raised when ESRI returns an error envelope in the response body (even on HTTP 200). Catch specific subtypes for recoverable conditions:

```python
try:
    result = await layer.query(where="invalid syntax %%")
except arc.AuthorizationError:
    print("Check service permissions")
except arc.NotFoundError:
    print("Layer or service not found")
except arc.ArcGISError as e:
    print(f"ESRI error {e.code}: {e.message}")
    print("Details:", e.details)
```

Token errors (`TokenExpiredError`, `TokenMissingError`) are handled internally by `Client` — it will attempt a refresh before propagating the exception, so you typically won't need to catch them.

`add_attachments()` and `update_attachments()` are the exception to this rule: retries will still happen, but `ArcGISError` will no longer be raised, instead it is captured per file and returned as a failed item in the `AttachmentsResult` (see [Attachments](#checking-for-failures_1)).

### Client errors

`ArchieClientError` and its subclasses cover configuration mistakes and invalid usage:

```python
try:
    service = arc.Service(
        client, "https://gis.example.com/server/rest/services/Address/GeocodeServer"
    )
except arc.InvalidServiceURL:
    print("Service takes a FeatureServer or MapServer path")
```

See the [Exceptions reference](api/exceptions.md) for the full hierarchy.
