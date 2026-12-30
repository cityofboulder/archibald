# Editing

Editing works on any layer that advertises the `Editing` capability, usually a FeatureServer layer. All editing methods accept a standard pandas `DataFrame` or geopandas `GeoDataFrame`. There is no need to construct ESRI JSON feature dicts by hand.

`edit_capabilities()` returns an `EditCapabilities` with what the layer allows: `apply_edits`, `update`, `rollback_on_failure` and `async_apply_edits`. Editing a layer that doesn't advertise `Editing` raises `LayerCapabilityError`.

## What happens automatically

Before any data reaches the API, archibald runs a serialization pipeline on your DataFrame:

1. **Field selection** — only fields the service marks as editable are included. Any DataFrame column that doesn't map to an editable field is dropped, and a `UserWarning` is emitted so you know what was excluded. For updates, the OBJECTID column is always carried through regardless of editability.
2. **Type coercion** — pandas types are converted to ESRI JSON-compatible values automatically:
    - Date and time fields → see [Date and time fields](#date-and-time-fields)
    - Nullable integers (`Int16`, `Int32`, `Int64`) → Python `int`; `pd.NA` → `null`
    - `float` → `NaN` becomes `null`
    - Strings → truncated to the field's defined `length` if one is set on the service, with a warning
3. **Geometry serialization** — if you pass a `GeoDataFrame`, each row's geometry is converted to ESRI JSON automatically. Null geometries are omitted from the feature dict rather than sent as null. The CRS is sent with it; see [Coordinate reference systems](#coordinate-reference-systems). A table has no geometry, so its rows are sent without it, and a `UserWarning` is emitted.
4. **Automatic batching** — large payloads are split into batches of about 1.8 MB each, which are POSTed concurrently, so you can write large DataFrames without worrying about request size limits. See [Batching and server-side async](#batching-and-server-side-async) to change the batch size or how batches are processed.

### Coordinate reference systems

A `GeoDataFrame`'s geometry is sent with its CRS, and the server projects it to the layer's, so the two don't have to match. Make sure the CRS is the one the coordinates are really in: a wrong one puts features in the wrong place. Without a CRS, the server reads the coordinates as being in the layer's, so set one with `gdf.set_crs(...)` if they aren't.

When the two CRSs use different datums, such as NAD 83 and WGS 84, the server chooses the datum transformation, which can move features by a meter or so compared with other software. To have pyproj choose it instead, project the data before writing:

```python
gdf = gdf.to_crs(await layer.crs())
```

### Date and time fields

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

## Append

Add all rows in a DataFrame as new features. OBJECTIDs are excluded and the service assigns them after upload:

```python
edits = await layer.append(df)

new_oids = [add.object_id for add in edits.add_results]
```

## Upsert

Insert rows that don't exist yet in the layer and update rows that do, matched by one or more key fields:

```python
edits = await layer.upsert(df, key_fields=["service_request_id"])
```

`upsert` reads only the features whose key could match a row of `df`, so a small upsert costs one lookup request however large the layer is. A large `df` is looked up in batches of up to 1,000 values, sent together: 1,000 rows for a one-field key, fewer with several key fields or a Date key.

## Sync

Full reconciliation: add missing rows, update changed rows, and delete rows that no longer appear in `df`:

```python
edits = await layer.sync(df, key_fields=["service_request_id"])
```

`sync` reads every feature's OBJECTID and key fields, since it needs the features `df` no longer has. A feature with a null key matches no row, so `sync` deletes it.

## Key fields

`key_fields` names the columns that together identify a feature, in `upsert` and `sync`.

- **Types:** key fields must be SmallInteger, Integer, BigInteger, OID, String, GUID, GlobalID, DateOnly or Date fields. Others, such as Double or TimestampOffset, raise `InvalidParameterError`.
- **Matching:** keys on both sides are converted as the write sends them, so keys written differently still match: `5` and `"5"`, a GUID in any case with or without braces, a datetime and the epoch milliseconds the layer returns. Date keys are compared to the second, or to the millisecond when the field shows `"precision": 1`. With `apply_coded_values=True`, domain names in key columns are translated to codes first.
- **Refused keys:** before anything is written, `InvalidParameterError` lists every key that can't find its feature again, with up to 5 examples of each problem:
    - a null key;
    - a value that can't be converted to the field's type, an Integer with a fractional part, a String longer than the field, or a Date string that isn't ISO 8601;
    - two rows with the same key once converted;
    - a row whose key matches more than one feature. The message lists the features' OBJECTIDs: remove the extras, which earlier upserts may have added, then run again. Features sharing a key that no row matches are left alone by `upsert` and deleted by `sync`.
- **Keys you can't write:** OBJECTID, GlobalID and fields that aren't editable can be keys, but every row must match a feature. A new row's key wouldn't be written, so the row would be added again on every run; unmatched rows raise `InvalidParameterError` instead.

## Skipping unchanged rows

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

## Fine-grained control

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

## Batching and server-side async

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

## Round-trip domain translation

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

## Checking for failures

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

### Matching results to your rows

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
