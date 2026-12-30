# Services and layers

A *service* is a FeatureServer or MapServer, and a *layer* is one layer or table in it. `Service` and `Layer` cover both kinds: what a service or layer can do comes from its metadata, not its class. A layer that can't run a method, such as editing a MapServer layer, raises `LayerCapabilityError` before sending a request.

## Services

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

## Layers

```python
layer = service.layer(0)          # sends no request

for layer in await service.layers():
    print(layer.layer_id, await layer.name(), await layer.layer_type())
```

`layers()` fetches every layer and table of the service in a single request. That request already carries each layer's metadata, so calling `name()`, `fields()` and the other getters on them costs nothing extra.

`layer(n)` doesn't send a request. Calling it twice with the same id gives back the same layer, so its metadata is fetched only once. To get from a layer back to its service, use `layer.service`.

## Layer metadata

```python
fields = await layer.fields()
print(fields.names)  # list of field name strings

objectid = await layer.objectid_field()
geometry_type = await layer.geometry_type()  # None for a table
crs = await layer.crs()
```

### Time zones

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

## Inspecting fields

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

Date fields that keep milliseconds have `"precision": 1` in their definition (a `precision` column in `to_frame()`); a Date field without it stores whole seconds. See [Date and time fields](editing.md#date-and-time-fields). Only `layer.fields()` has this key: query results leave it out.

`FieldsResult` also appears at `result.fields` on every `QueryResult`, where it is pre-filtered to only the fields that were returned by that query.

## Older classes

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
