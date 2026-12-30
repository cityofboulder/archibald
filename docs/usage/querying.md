# Querying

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

## Checking capabilities

`query_capabilities()` returns a `QueryCapabilities` with one field per flag the layer advertises, such as `statistics`, `distinct`, `returning_query_extent` and `spatial_relationships`. It reads the layer's cached metadata, so it costs no extra request.

```python
caps = await layer.query_capabilities()
print(caps)

if caps.statistics:
    ...
```

## Filtering

| Argument | ESRI REST parameter | Default |
|---|---|---|
| `where` | `where` | `"1=1"` (every feature) |
| `geometry` | `geometry`, `geometryType` | none |
| `in_sr` | `inSR` | the layer's spatial reference |
| `spatial_rel` | `spatialRel` | `"intersects"` |
| `relation_param` | `relationParam` | none |
| `distance` | `distance` | none |
| `units` | `units` | none |

### Attribute filters

`where` is a SQL WHERE clause. Date and time fields must be compared to a typed literal (`DATE '2024-01-01'`, `TIMESTAMP '2024-01-01 08:00:00'`); a bare string compared to a date field raises before the request is sent.

```python
result = await layer.query("status = 'open' AND created >= DATE '2024-01-01'")
```

### Spatial filters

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

## Features: `query()`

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

### Select specific fields

```python
result = await layer.query("1=1", out_fields=["object_id", "name", "status"])
```

`out_fields` takes a list or a comma-separated string. Field names are checked against the layer schema (case-sensitive), and an unknown name raises `InvalidParameterError`.

### Geometry control

```python
# Omit geometry (faster for attribute-only analysis)
result = await layer.query("1=1", return_geometry=False)

# Reproject to WGS 84
result = await layer.query("1=1", out_sr=4326)
```

When the layer's spatial reference is WKT-only or undeclared, `out_sr` defaults to 4326.

### Sorting

```python
result = await layer.query("1=1", order_by=["status", "created DESC"])
```

`order_by` takes `"FIELD"` or `"FIELD ASC|DESC"` entries, as a list or a comma-separated string. Without it, features are ordered by the object ID field so that pagination is deterministic.

### Windows

`result_offset` and `result_record_count` define a window of the ordered results. Pagination fills that window and stops, rather than fetching the whole result set:

```python
# The first feature only, in a single request
result = await layer.query("1=1", result_record_count=1)

# Every matching feature from position 500 onward
result = await layer.query("1=1", result_offset=500)

# 5,000 features starting at position 500, even past maxRecordCount
result = await layer.query("1=1", result_offset=500, result_record_count=5000)
```

### Converting results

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

### Coded-value domain translation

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

## Counts and IDs: `count()` and `ids()`

```python
n = await layer.count("status = 'open'")         # 42
oids = await layer.ids("status = 'open'")        # [3, 7, 12, ...]
```

`count()` returns the number of matching features. `ids()` returns their object IDs in ascending order, or an empty list when nothing matches. Servers return the full ID list in one request, so `ids()` never pages. ArcGIS's FeatureServer docs cap that list at 1 million IDs; if the server flags it as truncated, `ids()` raises `TruncatedResponseError` rather than return a partial list.

Both take only the [filter parameters](#filtering). They're much cheaper than `query()` when you don't need the features themselves.

## Extent: `extent()`

```python
ext = await layer.extent("status = 'open'", out_sr=4326)

ext.xmin, ext.ymin, ext.xmax, ext.ymax  # bounds
ext.crs                                 # 4326
ext.count                               # matching features (see below)
polygon = ext.to_shapely()              # the box as a shapely Polygon
```

`extent()` returns an `ExtentResult`: the bounding box of the matching features, its spatial reference, and a `count`. On ArcGIS Enterprise, `count` covers only features with geometry, so on a layer with null geometries it can be less than `count()`. ArcGIS Online counts every matching feature, and with `where="1=1"` it can return a cached layer extent that's looser than the features' bounds. When nothing matches, the bounds are `None`, `count` is 0 and `to_shapely()` returns an empty polygon.

`out_sr` sets the extent's spatial reference (WKID or WKT); it defaults to the layer's. Tables, and layers that don't advertise `supportsReturningQueryExtent`, raise `LayerCapabilityError`.

## Distinct values: `distinct()`

```python
result = await layer.distinct(["status", "district"], where="created >= DATE '2024-01-01'")
df = result.to_frame()
```

`distinct()` returns the unique combinations of values in the named fields among the matching features, as an attribute-only `QueryResult` ordered by those fields. It never returns geometry. `"*"` and the object ID field are rejected, since they're unique on every row.

When there are more combinations than the layer's `maxRecordCount`, `distinct()` pages through them on layers that advertise `supportsPaginationOnAggregatedQueries` (such as ArcGIS Online hosted layers). On other layers, which includes most ArcGIS Enterprise layers, it raises `TruncatedResponseError` rather than returning truncated results.

## Statistics: `statistics()`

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

Date values (`min`, `max`, `percentile_discrete` and group-by values) come back as UTC instants, like `query()`'s, even on layers that store dates in another zone. See [Time zones](services-and-layers.md#time-zones).

### Percentiles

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

### Aliases

`mean` is `avg`, and `median` is `percentile_discrete` at 0.5. Neither alias takes a value or an order: `{"med": ("VALUE", "median")}`. Because `median` is a percentile, it needs `supportsPercentileStatistics` and can't be combined with `having`. On an even number of rows, it returns the lower of the two middle values. To get the upper one, use `("VALUE", "percentile_discrete", 0.5, "desc")`.

### Grouping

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

### The result

`StatisticsResult` holds `rows` (a list of dicts) and `fields` (a `FieldsResult`). `to_frame()` puts the group-by columns first, then the outputs in the order requested, the same on every server. On joined ArcGIS Enterprise layers, qualified group-by fields come back under the names you passed.

`query_capabilities()` reports what the layer supports here in its `statistics`, `having_clause` and `percentile_statistics` fields.
