# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.7.1] - 2026-12-30

This release fixes how a `GeoDataFrame`'s geometry is written: features land in the right place when their CRS differs from the layer's, and geometries are no longer sent to tables.

### Fixed

- Writing a `GeoDataFrame` to a table no longer sends its geometry: `apply_edits()`, `append()`, `upsert()` and `sync()` warn and send only the attributes. See [Editing](https://cityofboulder.github.io/archibald/usage/editing/#what-happens-automatically).
- Writes send a `GeoDataFrame`'s CRS with its geometry, so the server projects it to the layer's. Before, the CRS was ignored and features in another CRS were saved in the wrong place; data labeled with the wrong CRS will now move. See [Coordinate reference systems](https://cityofboulder.github.io/archibald/usage/editing/#coordinate-reference-systems).

## [1.7.0] - 2026-12-29

This release adds geocoding: turn addresses into locations and back, one at a time or a whole DataFrame at once.

### Added

- `GeocodeService`, for geocoding with a locator (a GeocodeServer). See [Geocoding](https://cityofboulder.github.io/archibald/usage/geocoding/):
    - `suggest()` completes typed text,
    - `find_candidates()` finds one address,
    - `geocode()` finds many in batches, and
    - `reverse_geocode()` finds the address at or near each point.
- `Portal.geocoders()` lists the locators a portal offers its users. See [Locators](https://cityofboulder.github.io/archibald/usage/finding-services/#locators).
- Support for Esri's World geocoder: `for_storage=True` on `find_candidates()` and `reverse_geocode()` asks World for results you may store, and every World lookup except `suggest()` warns first that it may cost ArcGIS Online credits. See [Esri's World geocoder](https://cityofboulder.github.io/archibald/usage/geocoding/#esris-world-geocoder).
- `AttachmentsResult` and `AttachmentsQueryResult` can now be imported from `archibald`, like the other results.

### Changed

- `archibald.operations` no longer exports its classes, and `BaseService` is no longer exported from `archibald` or `archibald.services`. They're internal: use the methods on `Layer`, `Service` and the other public classes instead.

## [1.6.0] - 2026-12-20

This release makes `upsert` and `sync` faster and more dependable, and fixes how dates and times are written and read. `upsert` reads only the features it needs, keys match however they're written, and `hash_field` skips rows that haven't changed; DateOnly, TimeOnly and TimestampOffset fields work on writes and reads, and `statistics()` returns Date values as UTC. Some input that used to be written quietly now raises or warns: see Changed and Deprecated.

### Added

- Writes to DateOnly, TimeOnly and TimestampOffset fields convert values to the formats these fields take, from `date`, `time`, datetimes and ISO strings. Before, values were sent as they were, so a `date` couldn't be serialized. See [Date and time fields](https://cityofboulder.github.io/archibald/usage/editing/#date-and-time-fields).
- `Layer.time_zone(field)` gives the zone a layer stores a field's dates in, and `Layer.edit_fields_info()` its editor-tracking fields. See [Time zones](https://cityofboulder.github.io/archibald/usage/services-and-layers/#time-zones).
- `upsert()` and `sync()` take `hash_field`, a field holding a hash you compute of each row, and skip rows whose hash hasn't changed. See [Skipping unchanged rows](https://cityofboulder.github.io/archibald/usage/editing/#skipping-unchanged-rows).

### Changed

- `upsert()` and `sync()` raise `InvalidParameterError` before writing anything when a key can't find its feature again: a key field of a type such as Double or TimestampOffset, a key that is null, unconvertible or shared by two rows, or a row that matches more than one feature. See [Key fields](https://cityofboulder.github.io/archibald/usage/editing/#key-fields).
- `upsert()` reads only the features whose key could match a row, instead of the whole layer; a small upsert costs one lookup request. See [Upsert](https://cityofboulder.github.io/archibald/usage/editing/#upsert).
- `to_frame(parse_dtypes=True)` and `to_geodataframe(parse_dtypes=True)` now parse DateOnly, TimeOnly and TimestampOffset fields, for `query()`, `distinct()` and `statistics()`. See [Converting results](https://cityofboulder.github.io/archibald/usage/querying/#converting-results).

### Deprecated

- Date strings that aren't ISO 8601, such as `"03/05/2024"`, are converted by guessing their format and now raise a `FutureWarning` (shown by default); 2.0 won't convert them. Convert them first with `pd.to_datetime(..., format=...)`. See [Date and time fields](https://cityofboulder.github.io/archibald/usage/editing/#date-and-time-fields).

### Fixed

- `upsert()` and `sync()` added a row again when its key was written differently from the layer's, such as `5` and `"5"`, a datetime and epoch milliseconds, or a GUID in another case. Keys are now compared as the write sends them. See [Key fields](https://cityofboulder.github.io/archibald/usage/editing/#key-fields).
- Writes to a Date field from a column of strings or datetime objects raised `ValueError` when ISO strings had different UTC offsets, as across a daylight-saving change, and sent some values as null when the column mixed time zones, naive and tz-aware values, or ISO and other formats. Each value is now converted on its own. See [Date and time fields](https://cityofboulder.github.io/archibald/usage/editing/#date-and-time-fields).
- `statistics()` returned Date `min`, `max`, `median`/`percentile_discrete` and group-by values hours off on layers that store dates in a zone other than UTC (6 or 7 hours early in `America/Denver`). They now come back as UTC instants; if you corrected them yourself, stop. See [Time zones](https://cityofboulder.github.io/archibald/usage/services-and-layers/#time-zones).

## [1.5.1] - 2026-12-15

### Fixed

- Writes stored the wrong date for a Date column holding epoch milliseconds, as `to_frame()` returns them unless `parse_dtypes=True`: `append`, `apply_edits`, `upsert` and `sync` wrote them as times on 1970-01-01. Such values are now read as UTC epoch ms. In a column that also holds strings or datetimes, numbers are sent as null with a warning.

## [1.5.0] - 2026-12-15

This release adds a simpler way to work with services: one `Client`, one `Service` and one `Layer`, all on full service URLs, plus ways to find services through a portal or a server's directory. The 1.x classes keep working but now warn, and will be removed in 2.0.

### Added

- `Client(auth=None, *, ...)`, which replaces `ArchieClient`. `auth` defaults to `NoAuth()`, and there's no `base_url`: services and layers take full URLs. See [Client](https://cityofboulder.github.io/archibald/usage/client/).
- `Service` and `Layer`: one class each for FeatureServer and MapServer services and their layers. What a layer can do comes from its metadata, and a method it can't run raises `LayerCapabilityError` before sending a request. `service.layer(n)` returns one layer, and `service.layers()` every layer and table in one request. Raw ESRI query parameters such as `resultType` stay on the 1.x classes only. See [Services and layers](https://cityofboulder.github.io/archibald/usage/services-and-layers/).
- Ways to open a service or layer from what you start with. See [Finding services](https://cityofboulder.github.io/archibald/usage/finding-services/).
    - `from_url()` on `Service` and `Layer`, for an absolute REST URL.
    - `from_item()` on `Service` and `Layer`, for a portal item id, item page URL or `ItemInfo`. For an item that points at a whole service, `Layer.from_item()` takes `layer_id` or `layer_name`.
    - `Portal`, to search a portal's items with `search()` and look them up with `item()`, `item_groups()` and `org_id()`. Returns `SearchResult`, `ItemInfo` and `GroupInfo`; `ItemInfo.is_layer` says whether to open an item with `Layer` or `Service`.
    - `Server`, to list an ArcGIS Server's services with `folders()`, `services()` and `walk()`, and open one with `service()`. Returns `ServiceInfo` and `DirectoryListing`. `server.info()` returns a `ServerInfo` naming the portal the server belongs to, if any, and `service.server` is the server a service is on.
- `PortalTokenAuth`, for signing in to ArcGIS Online or an Enterprise portal. It replaces `UserTokenAuth`.
- `ServerTokenAuth`, for signing in to a standalone ArcGIS Server, one that belongs to no portal: `ServerTokenAuth(username, password, server_url="https://host/arcgis")`. See [Authentication](https://cityofboulder.github.io/archibald/usage/client/#authentication) for which one you need.
- `portal_url` and `server_url` on `ArcGISAuth`, which a custom auth can override, and `Client.auth`.

### Changed

- `FeatureLayer` and `MapLayer` are no longer subclasses of `FeatureService` and `MapService`, so `isinstance(layer, FeatureService)` is False. Use `layer.service` to reach the service.
- The service type in a path is matched case-insensitively, so a `featureserver` URL, as on some Living Atlas items, is accepted.
- `archibald.auth.ARCGIS_ONLINE_BASE_URL` is gone. `PortalTokenAuth` and `UserTokenAuth` default to ArcGIS Online, so leave the URL out or write `"https://www.arcgis.com"`.

### Deprecated

These keep working in 1.x with a `DeprecationWarning` and are removed in 2.0.

- `ArchieClient`. Use `Client(auth)`, and give each service its full URL, such as with `Service.from_url()`. See [`ArchieClient`](https://cityofboulder.github.io/archibald/usage/client/#archieclient) for a before-and-after.
- `FeatureService`, `MapService`, `FeatureLayer`, `MapLayer` and `BaseLayer`. Use `Service` and `Layer`: `FeatureLayer(client, service_path, layer_id)` becomes `Service(client, url).layer(layer_id)`, with the service's full URL. The warning names the line in your code that builds or subclasses one, or imports `BaseLayer`. See [Older classes](https://cityofboulder.github.io/archibald/usage/services-and-layers/#older-classes).
- `UserTokenAuth`. Use `PortalTokenAuth`, with `portal_url` in place of `base_url`, and pass it and `expiration` by keyword.

### Fixed

- `fields()` on a group or raster layer returned a `FieldsResult` whose `names` raised `TypeError`. It now returns an empty one.
- `sync()` and `upsert()` on a layer that doesn't allow editing sent a query before raising `LayerCapabilityError`. They now raise first.
- A client without credentials no longer sends a request twice when the server answers with a token error.

### Security

- The token goes only to the host of the auth's `portal_url` or `server_url` (and of `ArchieClient`'s `base_url`), plus `*.arcgis.com` for an ArcGIS Online sign-in, and over http only to a host configured with an http URL. It used to go with every request. A request to any other host is sent without it, and a resulting `TokenMissingError` says why. See [Where the token goes](https://cityofboulder.github.io/archibald/usage/client/#where-the-token-goes).
- The cached token no longer appears in debug output, and the `TokenRefreshError` for a failed sign-in names the error type instead of chaining the `httpx` error, so tracebacks can't show the password.

## [1.4.0] - 2026-12-07

### Added

- A query method for each kind of answer the `/query` endpoint gives, on feature and map layers. All of them take the same filter parameters. See [Querying](https://cityofboulder.github.io/archibald/usage/querying/) in the usage guide.
    - `count()` and `ids()`: the number of matching features, and their object IDs in ascending order.
    - `extent()`: the bounding box of the matching features, as an `ExtentResult`. On ArcGIS Enterprise its `count` covers only features with geometry, so it can be less than `count()`.
    - `distinct()`: the unique combinations of values in the named fields, as an attribute-only `QueryResult`.
    - `statistics()`: aggregates (`count`, `sum`, `avg`, `min`, `max`, `stddev`, `var` and percentiles), optionally grouped with `group_by` and filtered with `having`, as a `StatisticsResult`. `stats` follows pandas named aggregation: `{"avg_value": ("VALUE", "avg")}`.
    - `distinct()` and `statistics()` page past `maxRecordCount` on layers that support it, and raise `TruncatedResponseError` on the rest (most ArcGIS Enterprise layers) rather than return truncated results.
- Spatial filters on `query()` and every new query method: `geometry` (shapely, ESRI JSON or simple syntax), `in_sr`, `spatial_rel` (simple names such as `"intersects"` or `"within"`, or a DE-9IM pattern with `"relation"` and `relation_param`), and `distance` and `units` to buffer the geometry. ArcGIS Online hosted layers honor `"relation"` and `"disjoint"` only in `count()`.
- `order_by`, `result_offset` and `result_record_count` on `query()`, replacing the raw `orderByFields`, `resultOffset` and `resultRecordCount` kwargs. A window larger than `maxRecordCount` is paged, not truncated.
- The new methods and parameters are validated against the layer before anything is sent. Invalid input raises `InvalidParameterError`, and a feature the layer doesn't advertise raises `LayerCapabilityError`, instead of the server's generic 400.
- `query_capabilities()`, `attachment_capabilities()` and `edit_capabilities()`, returning the new `QueryCapabilities`, `AttachmentCapabilities` and `EditCapabilities`: what a layer supports, read from its metadata without an extra request.
- `geometry_type()` on layers.
- `TruncatedResponseError`, a `ServiceError` raised when the server cuts a response short and archibald can't fetch the rest.
- The type aliases `SpatialRel`, `DistanceUnit`, `StatisticType` and `StatisticTuple`, exported from `archibald` along with the new classes.

### Changed

- `query()` raises `InvalidParameterError` on a `resultPaginationToken` kwarg, since `query()` pages every result itself.

### Deprecated

These keep working in 1.x with a `DeprecationWarning` and are removed in 2.0.

- Passing `out_fields`, `return_geometry`, `out_sr` or `apply_coded_values` to `query()` positionally. Pass them by keyword; `where` stays positional. Every `query()` parameter after `where` is now keyword-only in its signature.
- Raw `query()` kwargs that now have a named param: `outFields` → `out_fields`, `returnGeometry` → `return_geometry`, `outSR` → `out_sr`, `inSR` → `in_sr`, `spatialRel` → `spatial_rel` (simple names, e.g. `"intersects"`), `relationParam` → `relation_param`, `orderByFields` → `order_by`, `resultOffset` → `result_offset`, `resultRecordCount` → `result_record_count`. `geometryType` is no longer needed; it's inferred from `geometry`. They behave as before. Other raw kwargs don't warn yet; 2.0 replaces them with named params.
- ESRI unit names for `query(units=...)`, such as `"esriSRUnit_Meter"`. They're mapped to the simple name (`"meters"`).
- The `supports_*` capability accessors, replaced by fields of the new capability classes:
    - `supports_query()` → `query_capabilities().query`
    - `supports_attachments()` → `attachment_capabilities().enabled`, `supports_query_attachments()` → `.query`, `supports_query_attachments_count_only()` → `.query_count_only`, `supports_query_attachments_order_by_fields()` → `.query_order_by_fields`
    - `supports_apply_edits()` → `edit_capabilities().apply_edits`, `supports_async_apply_edits()` → `.async_apply_edits`, `supports_rollback_on_failure()` → `.rollback_on_failure`, `supports_update()` → `.update`
- `archibald.errors.failed_items()`. Use `failure_error()` for the error dict.

### Fixed

- `query()` raises `InvalidParameterError` on kwargs that select another response mode (`returnCountOnly`, `outStatistics`, ...), naming the method to use. Previously these calls returned an empty result or failed with a 400 ([#10](https://github.com/cityofboulder/archibald/issues/10)).
- A comma-separated `out_fields` string with spaces after the commas (`"Name, Status"`) no longer raises for an unknown field.
- `query()` raises `InvalidParameterError` when `out_fields` names a field more than once. Previously a MapServer silently dropped that field from the results.
- `crs()` returned 3857 for any service without a `latestWkid`, so `query()` could return geometries in the wrong spatial reference. It now falls back to `wkid`, then WKT, and returns `None` when the service declares none. For those layers `query()` returns geometries in 4326, and a WKT `out_sr` raises `InvalidParameterError`, since GeoJSON can't carry WKT.
- `query()` no longer skips or repeats features when the layer is edited while results are paged. Through `upsert()` and `sync()`, a skipped feature could be added again as a duplicate.
- A failed page in a paged `query()` raises its own error, instead of an `ExceptionGroup` that `except ServiceError` couldn't catch.
- `query()` and `ids()` no longer return partial results when the server truncates a response: an oversized page is split and fetched again, and a truncated ID list raises `TruncatedResponseError`.

## [1.3.1] - 2026-12-02

### Fixed

- `objectid_field()` now finds the OBJECTID field by its `esriFieldTypeOID` type when layer metadata has no `objectIdField` key, which ArcGIS Enterprise MapServer layers leave out. It used to assume the name `"OBJECTID"`. That made `query()` fail with a 400 on map layers whose ID field has another name (such as `OID`, or a table-qualified name on joined layers), and on others it ordered and paged by the wrong field. A layer with no ID field now raises `LayerCapabilityError` instead of sending a request.

## [1.3.0] - 2026-11-24

### Changed

- Async `applyEdits` batches are now bounded to `max_concurrent_jobs` (default 4) server-side jobs at a time, shared across everything using the same `ArchieClient`. Previously every batch was submitted at once, so a large edit queued dozens or hundreds of jobs on the server and the later batches could exhaust `poll_timeout` while still waiting their turn; the resulting `TimeoutError` cancelled the remaining batches while the server went on to commit them. `poll_timeout` now measures a job's own run time, starting once it holds a job permit. Total wall time is unchanged when the server was the bottleneck. Raise `max_concurrent_jobs` if the target service runs more jobs in parallel than the default.
- `ApplyEditsOperation.execute()`'s `poll_timeout` now defaults to the client's `job_timeout` (300 s unless changed) instead of a fixed 300 s. Passing it explicitly behaves as before.
- The private `ArchieClient._limiter` and `_timeout` attributes are now `_request_limiter` and `_request_timeout`, to distinguish them from the new job limiter and timeout. The public `timeout` and `max_concurrent_requests` constructor parameters are unchanged.

### Fixed

- `add_attachments()` and `update_attachments()` no longer abort the batch when one item fails for a non-ESRI reason (unreadable file, timeout or connection error, HTTP error status, malformed response, failed token refresh). Previously the exception cancelled every sibling upload and discarded completed results. These are now `success=False` items in `AttachmentsResult`, one per input, in order.
- `delete_attachments()` now returns a failed request as `success=False` items, one per attachment in that feature's request, instead of raising and cancelling the other features' deletes. An attachment missing from the server's response is also a `success=False` item rather than a `KeyError`. Callers that wrapped it in `try/except ArcGISError` should check `has_failures` instead.
- `apply_edits()` no longer raises or cancels the other batches when one batch fails. That covers a rolled-back batch, a transport or HTTP error, and an async job that fails or times out. Previously the first failure cancelled sibling batches while the server might still commit them, discarded results from batches that had already succeeded, and surfaced as an `ExceptionGroup` that `except ServiceError` could not catch. Each edit in a failed batch is now a `success=False` item in `ApplyEditsResult`, in input order. Callers that wrapped `apply_edits()` in `try/except` should check `has_failures` instead.
- Async `applyEdits` polling now retries a status or `resultUrl` request that fails with a network error or a 5xx response, using the usual backoff, until `poll_timeout` runs out. Previously one failed status check raised and abandoned a job that was still running on the server. ESRI errors and 4xx responses still raise immediately.
- `QueryOperation` now sends `/query` requests (initial, count, and paging) as POST with a form-encoded body instead of GET. Long `where` clauses, such as large `OBJECTID IN (...)` lists, previously exceeded server and proxy URL length limits and failed.

### Added

- `use_server_async` on `apply_edits()`, `append()`, `upsert()`, `sync()`, `ApplyEditsOperation.execute()`, and `ArchieClient`.
    - `None` (the default) keeps today's behavior: async only for multi-batch edits on layers that advertise `supportsAsyncApplyEdits`.
    - `True` submits every batch as a server-side async job. On a layer without async support, `FeatureLayer` methods warn and send synchronously instead.
    - `False` always sends synchronously. A failed synchronous batch reports a definite outcome unless the request itself times out, which makes failures easier to sort and retry.
    - A value passed to an individual call takes precedence over the client's.
- `max_batch_bytes` in the same places sets the approximate size limit for each `applyEdits` request. It defaults to 1.8 MB, as before, and accepts values from 1 byte to 6 MB. An out-of-range value raises `ConfigurationError` from `ArchieClient` and `InvalidParameterError` per call.
- `apply_edits()`, `append()`, `upsert()`, and `sync()` also accept `poll_timeout`, which was previously available only on `ApplyEditsOperation.execute()`.
- `append()`, `upsert()`, and `sync()` accept `rollback_on_failure` (default `True`) and pass it to `apply_edits()`, which already accepted it.
- `ArchieClient` accepts `max_concurrent_jobs` (default 4) and `job_timeout` (default 300 s) to bound concurrent async server-side jobs and set their default per-job timeout.
- Failed `applyEdits` items not built from an ESRI error dict carry `error["exception"]` and `error["outcome_unknown"]`, matching attachments. Items from a failed async batch also carry `error["status_url"]`. Retrying an add whose outcome is unknown could create a duplicate.
- Failed attachment items not built from an ESRI error dict carry `error["exception"]` (exception class name) and `error["outcome_unknown"]`, which is `True` when the server may have applied the change despite the failure (e.g. a read timeout or 5xx). Retrying an unknown `add_attachments()` could create a duplicate.
- `ApplyEditsResult.to_frame()` returns one row per edit: the input row it came from followed by `_edit_`-prefixed metadata (kind, status, OBJECTID, GlobalID, and the error dict flattened into columns). `include_input=False` gives the metadata alone and `include_metadata=False` the input rows alone. A GeoDataFrame input gives a GeoDataFrame back.
- `ApplyEditsResult.filter(kinds=, statuses=)` returns a result with only the matching edits, e.g. `edits.filter(kinds="adds", statuses="failed").to_frame(include_metadata=False)` for the rows to retry.
- `EditResultItem.status` is `"succeeded"`, `"failed"`, or `"unknown"` (the server may have applied it). `EditResultItem.kind` and `EditResultItem.position` give an `applyEdits` item's kind and its row position in that kind's input; both are `None` on attachment results. New `EditKind` and `EditStatus` type aliases are exported from `archibald`.
- `sync()` passes the features to delete with their key fields, so their key values appear in `to_frame()`.

### Deprecated

- `ApplyEditsResult.merge()` and `ApplyEditsResult.from_esri_response()` emit `DeprecationWarning` and will be removed in 2.0. Both only assemble results inside `applyEdits`; results come from the `FeatureLayer` edit methods.

## [1.2.6] - 2026-11-22

### Fixed

- `query()` now honors a caller-supplied `resultOffset` / `resultRecordCount`. Previously, when the first response set `exceededTransferLimit`, automatic pagination counted the whole layer, started its pages at `maxRecordCount` and overwrote `resultRecordCount`, so `resultRecordCount=1` returned the first feature plus everything from `maxRecordCount` onward, silently skipping the rows in between. Pagination now fills only the requested window, and makes no extra requests when the first page already satisfies `resultRecordCount`.
- Pagination no longer assumes the first page held exactly `maxRecordCount` features; later pages are sized and offset from what the first page actually returned, so a server returning smaller pages no longer leaves gaps.
- The pagination count request now carries the query's filters (`geometry`, `objectIds`, `time`, etc.) instead of only `where`, so the page plan matches the real number of matches instead of issuing empty extra requests.

## [1.2.5] - 2026-10-16

### Fixed

- `apply_edits(rollback_on_failure=False)` now sends `rollbackOnFailure=false` to the server. Previously the parameter was omitted unless `True`, so ESRI's documented default of `true` always applied and any failing edit rolled back its whole batch.
- On layers without `supportsRollbackOnFailureParameter`, the warning said edits would proceed without rollback; per ESRI, those layers always roll back. Requesting `rollback_on_failure=False` on such a layer now warns once from `FeatureLayer.apply_edits()` that the server will roll back each failing batch.
- `supports_rollback_on_failure()` now reads `supportsRollbackOnFailureParameter` from the layer root instead of `advancedEditingCapabilities`, where ESRI never puts it. It previously returned `False` for every layer.

### Changed

- `rollback_on_failure` now defaults to `True` in `FeatureLayer.apply_edits()` and `ApplyEditsOperation.execute()`, matching ESRI's default. Effective behavior for callers using the default is unchanged, since the server was already rolling back.
- Rollback being per batch is now documented on `apply_edits()` instead of warned on every large edit.

## [1.2.4] - 2026-10-14

### Fixed

- String values are now truncated to a field's `length` measured in UTF-8 bytes instead of characters. Values containing emoji or curly quotes previously passed the character check but were rejected by `applyEdits` with `Invalid column value`; non-ASCII text is now truncated earlier as a result.

## [1.2.3] - 2026-10-07

### Fixed

- `add_attachments()` and `update_attachments()` no longer abort the whole batch when ESRI rejects a single file (e.g. an [unsupported attachment type](https://developers.arcgis.com/documentation/glossary/attachment/), which the server answers with an `AuthorizationError`). Previously the exception was raised inside the `anyio` task group, cancelling every sibling upload and discarding all per-item results. Server rejections are now returned as `success=False` items in `AttachmentsResult` carrying the raw server error dict, so `has_failures` and `failed` report them. Callers that wrapped these methods in `try/except AuthorizationError` (or `ArcGISError`) should check `has_failures` instead.

## [1.2.2] - 2026-08-27

### Fixed

- `ArchieClient` now bounds the number of concurrent in-flight requests (default 20, matching httpx's own `max_keepalive_connections` default; tunable via the new `max_concurrent_requests` constructor parameter). Previously, fan-out callers like `apply_edits()` batching launched every batch POST at once with no cap, which could exhaust the underlying `httpx` connection pool on large payloads (e.g. ~188k records split into dozens of batches) and raise `httpx.PoolTimeout`, aborting the whole operation via `anyio`'s task-group cancellation. The limit is enforced once in `ArchieClient._request()`, so it also protects query paging and bulk attachment operations.

## [1.2.1] - 2026-08-27

### Fixed

- Versioning is now tracked differently inside `pyproject.toml`: the tool will present clear dev tags if someone ever builds directly from main. Uses the `no-guess-dev` version scheme.
- `_coerce_guid` now used for `esriFieldTypeGUID`/`esriFieldTypeGlobalID` fields instead of `_coerce_string`. The previous coercer would fail if the GUIDs in question were not formatted correctly. This function upper-cases incoming guids, wraps them in braces if they are not already present, and handles null entries cleanly.

## [1.2.0] - 2026-07-07

### Added

- `QueryOperation.execute()` now validates `where` clauses that reference `esriFieldTypeDate`, `esriFieldTypeDateOnly`, `esriFieldTypeTimeOnly`, or `esriFieldTypeTimestampOffset` fields, raising `InvalidParameterError` when a date/time literal is bare (missing the `DATE`/`TIMESTAMP`/`TIME` keyword), uses a keyword not valid for the field's type, or doesn't match the required value format. Covers simple comparisons (`=`, `<>`, `!=`, `>=`, `<=`, `>`, `<`), `[NOT] BETWEEN ... AND ...`, and `[NOT] IN (...)`. No auto-reformatting — this only catches the mistake early instead of letting ESRI reject or silently mishandle the query.

### Fixed

- `FieldsResult.filter(types=...)` now accepts `esriFieldTypeDateOnly`, `esriFieldTypeTimeOnly`, and `esriFieldTypeTimestampOffset`, which were missing from the valid ESRI field type list. The `InvalidParameterError` raised for an unrecognized type now points to the ArcGIS web map specification's field object reference instead of a stale enterprise-sdk link.

## [1.1.4] - 2026-07-06

### Fixed

- `FeatureLayer._validate_key_fields` and `FeatureLayer._diff` no longer raise `AttributeError` when `upsert()`/`sync()` are called with an empty (0-row) `DataFrame`. Composite key construction previously used `.astype(str).agg("||".join, axis=1)`, which pandas silently degrades to returning an empty `DataFrame` instead of a `Series` when there are no rows to infer the row-wise reduction shape from. Extracted into `_composite_key`, using vectorized string concatenation that always returns a `Series` regardless of row count. `sync()` called with an empty `DataFrame` now correctly deletes every existing feature in the layer, with no added guard against full-layer deletion.

## [1.1.3] - 2026-06-29

### Fixed

- `_coerce_datetime` no longer raises `AttributeError` when serializing a date column that contains only null values (object-dtype Series with no `.dt` accessor). Object-dtype Series are now passed through `pd.to_datetime(errors="coerce")` before the timezone logic runs, enabling columns sourced from uncontrolled inputs — Python `datetime` objects, `pd.Timestamp` values, or ISO-format strings — to be coerced correctly. Values that cannot be parsed are sent as null with a `UserWarning`; Series that resolve entirely to `NaT` (all-null or all-unparseable) are returned as all-`None` without a spurious timezone warning.

## [1.1.2] - 2026-06-29

### Fixed

- `ArchieClient` now defaults to a 60-second request timeout instead of httpx's built-in
  5-second default. The timeout is configurable via a new `timeout` constructor parameter
  (`float`, `httpx.Timeout`, or `None` to disable). Large `applyEdits` batches no longer
  raise `ReadTimeoutError` under the default configuration.

## [1.1.1] - 2026-06-26

### Fixed

- Async `applyEdits` polling now uses the correct mixed-case ESRI status strings (`"Completed"`, `"CompletedWithErrors"`) instead of the all-caps `"COMPLETED"` that never matched, causing the poll loop to run until `poll_timeout` was exhausted even after the server had already committed all edits.
- A `"Failed"` async job status now raises `ServiceError` immediately rather than polling until timeout.
- Removed a redundant ESRI error-envelope check inside `_poll_status`; the client's `@handle_esri_errors` decorator already raises before the response reaches the polling loop.

## [1.1.0] - 2026-06-25

### Added

- `BaseLayer.supports_attachments()` checks whether a layer advertises `hasAttachments: true` in its metadata. Promoted from `FeatureLayer` so both feature and map layers inherit it.
- `BaseLayer.supports_query_attachments()`, `BaseLayer.supports_query_attachments_count_only()`, and `BaseLayer.supports_query_attachments_order_by_fields()` report `supportsQueryAttachments` / `supportsQueryAttachmentsCountOnly` / `supportsQueryAttachmentsOrderByFields` from the layer's `advancedQueryCapabilities`.
- `BaseLayer.attachment_fields()` returns a `FieldsResult` built from the layer metadata's `attachmentFields`, describing the columns available on each attachment.
- `BaseLayer.attachment_properties()` returns the layer metadata's `attachmentProperties` crosswalk — each entry maps a camelCase `queryAttachments` response property to its ESRI attachment-table `fieldName` with an `isEnabled` flag.
- `BaseLayer.query_attachments()` queries attachments on feature and map layers, exposing every ESRI `queryAttachments` parameter as a named argument. Guards on `supports_query_attachments()` and, for `return_count_only`, on `supports_query_attachments_count_only()` — the latter raises `LayerCapabilityError` on map layers, which do not support count-only.
- `AttachmentsQueryResult` aggregates the returned `attachmentGroups` plus the layer's `attachmentProperties` crosswalk. `to_frame()` flattens `attachmentInfos` into one row per attachment via `pd.json_normalize` (propagating `parentObjectId`/`parentGlobalId`), or returns one row per parent feature when counting only. Columns are projected onto the crosswalk's enabled entries so empty and non-empty results share an identical schema; `to_frame(use_field_names=True)` renames the default camelCase response columns to their ESRI attachment-table field names (e.g. `name` → `ATT_NAME`). Response-only columns with no crosswalk entry (e.g. `url` from `return_url`) are preserved under either naming mode. When the layer omits `attachmentProperties`, the frame falls back to the raw response columns; requesting `use_field_names` in that case cannot be honored and emits a warning.
- `QueryAttachmentsOperation` validates parameter combinations (requires at least one of `object_ids`/`global_ids`/`definition_expression`, rejects supplying both `object_ids` and `global_ids` since the server silently ignores the former, requires `size` to be a single minimum or a `(min, max)` pair with a present minimum since the server ignores a max-only range, rejects `keywords` / `return_metadata` when the layer's `attachmentProperties` mark the `keywords` / `exifInfo` property disabled, and rejects `order_by_fields` when the layer does not advertise `supportsQueryAttachmentsOrderByFields`), maps named arguments to camelCase API parameters, calls the `queryAttachments` endpoint, and attaches the layer's `attachmentProperties` crosswalk to the result.
- `FeatureLayer.add_attachments()` uploads one or more files to one or more features concurrently via `anyio` task groups. Accepts a scalar `object_id` with a single file (single mode), a scalar `object_id` with an iterable of files (fan-out mode), or parallel `object_ids` and `files` iterables (multi mode). Accepts `Path`, open binary file objects, or raw `bytes`; filenames are auto-detected from the file object and MIME types are guessed from the resolved filename. Guards on `supports_attachments()` and raises `LayerCapabilityError` when the layer does not support attachments.
- `FeatureLayer.update_attachments()` replaces the files of one or more existing attachments concurrently. Accepts the same single / fan-out / multi calling modes as `add_attachments()`, with a parallel `attachment_ids` argument identifying the attachment to replace in each case. Guards on `supports_attachments()` and `supports_update()`, raising `LayerCapabilityError` when the layer does not support attachments or updating.
- `FeatureLayer.supports_update()` reports whether the layer's `capabilities` include the `Update` operation.
- `FeatureLayer.delete_attachments()` deletes one or more attachments from one or more features. Accepts a scalar `object_id` with a scalar `attachment_id` (single mode), a scalar `object_id` with an iterable of `attachment_ids` (fan-out mode), or parallel `object_ids` and `attachment_ids` iterables (multi mode). Groups pairs by OBJECTID internally and fires one concurrent `deleteAttachments` request per unique feature. Result order matches input pair order. Guards on `supports_attachments()` and raises `LayerCapabilityError` when the layer does not support attachments.
- `AttachmentsResult` aggregates per-attachment `EditResultItem` results from add and delete operations. Exposes `has_failures` and `failed` properties, and `to_frame()` which returns a `DataFrame` with error dicts flattened into prefixed columns via `pd.json_normalize`.
- `BaseAttachmentUploadOperation` holds the shared attachment-upload machinery (coercion of parallel iterables, filename resolution, MIME-type guessing, file reading, and concurrent POSTs); concrete subclasses set `_endpoint` (the per-feature endpoint action, from which the response key `f"{_endpoint}Result"` is derived). `AddAttachmentsOperation` (`addAttachment`) and `UpdateAttachmentsOperation` (`updateAttachment`) subclass it. `_coerce_attachments` accepts an optional `attachment_ids` iterable, threaded into each POST as the `attachmentId` form field when updating.
- `DeleteAttachmentsOperation` accepts flat `(object_id, attachment_id)` pairs, groups them by OBJECTID, and fires one concurrent `deleteAttachments` POST per unique feature. Maps response items back to input order by matching on the returned attachment OID.

### Changed

- `EditResultItem` extracted from `apply_edits_result.py` into its own `models/edit_result_item.py` module so it can be imported independently. Re-exported from `apply_edits_result.py` to preserve existing import paths.

## [1.0.0] - 2026-06-01

### Added

- Add a suite of exceptions split into those that are raised by the ESRI API (`ArcGISError`) and those raised by the `archie` tool itself (`ArchieClientError`).
- Error handling for quirky ESRI response errors. Functions exist for both parsing ESRI errors (`parse_esri_error()`) and handling ESRI errors for callers as a decorator (`handle_esri_errors()`).
- Base async auth handler class called `ArcGISAuth` that mandates a `get_token()` method in any subclasses.
- User token auth flows, where a user supplies a username and password in exchange for a token from ESRI's generateToken endpoint. Implemented as `UserTokenAuth`.
- Base httpx client that handles authentication, enforces response formatting, and routes get and post requests from any endpoint. Implemented as `ArchieClient`.
- Base service class that handles service metadata retreival, url validation, and client injection, implemented as `BaseService`.
- `QueryResult` data class will be returned from all feature layer queries. Has attributes for features returned, field names, whether features are geojson, and the output crs if geometries are returned.
- `FieldsResult` data class returned from querying a feature layer for field names, types, etc.
- `QueryOperation` executes queries against a feature layer with automatic pagination. Validates requested field names against the layer's field metadata, builds ESRI REST query parameters with deterministic `OBJECTID ASC` ordering by default, and fans out remaining pages in parallel via `anyio` task groups when `exceededTransferLimit` is returned. Geometry output is always encoded as GeoJSON; CRS defaults to the layer's native spatial reference when `out_sr` is not provided.
- `FeatureLayer` service class represents a single ESRI FeatureServer layer. Caches layer-level metadata (field definitions, `objectIdField`, `globalIdField`, capabilities) on first access. Exposes `objectid_field()`, `globalid_field()`, `supports_query()`, and `fields()` accessors. Provides a `query()` method that guards against layers lacking query capability and delegates to `QueryOperation`.
- `NoAuth` auth handler for anonymous/public ArcGIS services. Satisfies the `ArcGISAuth` interface but injects no token.
- `FeatureService` service class representing a FeatureServer endpoint; validates the service path and provides service-level metadata.
- `MapService` service class representing a MapServer endpoint; same metadata interface as `FeatureService`.
- `BaseLayer` abstract base class for individual service layers. Extends `BaseService` with a `layer_id` parameter. Caches layer-level metadata (fields, `objectIdField`, `globalIdField`, capabilities) on first access and exposes `objectid_field()`, `globalid_field()`, `supports_query()`, `fields()`, and `query()`.
- `MapLayer` read-only layer class for MapServer layers. Inherits MapServer path validation from `MapService` and query capability from `BaseLayer`.
- `ApplyEditsResult` and `EditResultItem` data classes model the response from `applyEdits`. `ApplyEditsResult` exposes `has_failures`, `failed_adds`, `failed_updates`, and `failed_deletes` properties and supports merging multiple per-batch results via `ApplyEditsResult.merge()`.
- `ApplyEditsOperation` executes `applyEdits` calls against a `FeatureLayer`. Serializes adds (OBJECTID excluded) and updates (OBJECTID included), normalizes deletes from `DataFrame`, `Series`, or `list[int]`, greedy-packs payloads into ≤ 1.8 MB batches, fans out batch POSTs in parallel via `anyio` task groups, and polls async job status with exponential backoff (0.5–5 s) when the layer declares async edit support.
- `FeatureLayer.apply_edits()` accepts `adds`, `updates`, and `deletes` (all optional) and delegates to `ApplyEditsOperation`. Issues a `UserWarning` when `rollback_on_failure=True` but the layer does not advertise that capability.
- `FeatureLayer.append()` convenience method that adds all rows of a `DataFrame` or `GeoDataFrame` as new features.
- `FeatureLayer.upsert()` queries the layer to identify existing keys, partitions incoming rows into adds and updates, and applies both in a single `apply_edits` call. Raises `InvalidParameterError` if key fields are unknown or produce duplicates.
- `FeatureLayer.sync()` performs a full dataset replacement keyed on caller-supplied fields: adds absent features, updates matching ones, and deletes features in the layer that have no match in the incoming data.
- `FieldsResult.filter()` returns a new `FieldsResult` restricted by any combination of field names, ESRI type strings, editability, or nullability. `names` and `types` are mutually exclusive; raises `InvalidParameterError` on unrecognised type strings.
- `FieldsResult.domain_maps` property returns `{field_name: {"to_name": {code: name}, "to_code": {name: code}}}` for all fields carrying a `codedValue` domain. Fields without a domain or with a non-`codedValue` domain type (e.g. `range`) are excluded.
- `QueryResult.to_frame()` and `QueryResult.to_geodataframe()` convert query results to `pandas.DataFrame` and `geopandas.GeoDataFrame` respectively. Both accept `parse_dtypes=True` to apply ESRI→pandas type coercions automatically (dates to UTC-aware datetime, integer fields to nullable `Int64`/`Int32`, etc.). `to_geodataframe()` raises `MissingGeometryError` when the result contains no geometry.
- `QueryResult.apply_coded_values` flag: when `True`, `to_frame()` and `to_geodataframe()` automatically translate coded domain values to their human-readable names after type coercion. Set by passing `apply_coded_values=True` to `BaseLayer.query()`.
- `geometry_to_esri()` converts shapely geometries (Point, MultiPoint, LineString, MultiLineString, Polygon, MultiPolygon) to ESRI JSON dicts with Z-coordinate support. Returns `None` for null geometries; raises `InvalidParameterError` for unsupported types.
- `serialize_features()` converts a `DataFrame` or `GeoDataFrame` to ESRI feature dicts, applying outbound type coercions and optionally pairing geometry. Issues a `UserWarning` for columns that are skipped (non-editable or absent from field metadata). Accepts `apply_coded_values=True` to translate human-readable domain names back to their codes before type coercion.
- `pack_batches()` greedy-packs serialized features and delete IDs into POST body dicts capped at a configurable byte limit (default 1.8 MB).
- `recode_domains(df, fields, *, direction)` added to `archie.serializers._coercions`. Translates coded domain values bidirectionally: `from_esri` maps codes to names, `to_esri` maps names to codes. Unmapped values pass through unchanged. Emits a `UserWarning` when mapped and unmapped non-null values coexist in the same column, as the result will be mixed-type.
- `ApplyEditsOperation.execute()` accepts a `poll_timeout` keyword argument (default 300 s) that caps how long the async polling loop will wait for a server-side job to complete before raising `TimeoutError`.

### Changed

- `enforce_types(df, fields, *, direction)` added to `archie.serializers._coercions` as a unified ESRI ↔ pandas type-coercion function. `direction="from_esri"` applies `ESRI_TO_PANDAS` conversions (integer fields → nullable dtype, dates → UTC-aware datetime); `direction="to_esri"` applies `PANDAS_TO_ESRI` conversions for serialization. `QueryResult._apply_esri_types` and `_coerce_columns` both delegate to it internally.
- `BaseLayer.query()`, `FeatureLayer.apply_edits()`, `append()`, `upsert()`, and `sync()` all accept an `apply_coded_values` keyword argument (default `False`) that threads through to the serialization and result-construction layers.
- `FeatureLayer` now inherits from both `FeatureService` and `BaseLayer` via cooperative MRO; previously it inherited directly from `BaseService`.
- Layer classes (`FeatureLayer`, `MapLayer`, `BaseLayer`) moved to a `services/layers/` sub-package.
- `FieldsResult.names` is now a computed property (was a plain attribute). The `editable_only` parameter is removed; use `FieldsResult.filter(editable=True)` instead.
- `FieldsResult.field_type_map` replaces the former `esri_field_types` attribute.
- Custom exception classes from `archie.errors` are now used consistently throughout the package in place of built-in Python exceptions.
- Import paths simplified: all public symbols are re-exported from their respective sub-package `__init__.py` files.
- `ApplyEditsOperation` now uses server-side async editing only when the payload spans multiple batches. Single-batch payloads always use the synchronous path to avoid unnecessary polling round-trips.

### Fixed

- `ArchieClient` now validates that the base URL ends with `rest/services` at construction time, raising `InvalidServiceURL` on mismatch.
- Query pagination now correctly detects `exceededTransferLimit` in the response body before fanning out additional page requests.
- CRS defaults correctly to the layer's native spatial reference when `out_sr` is not supplied to `QueryOperation`.
- `LayerCapabilityError` is raised (instead of a generic exception) when a caller attempts to query a layer that lacks query capability.
- `UserTokenAuth` token request now sends `referer` instead of `requestip` in the POST body, matching the ESRI `generateToken` API contract.
- Async `applyEdits` polling now uses the correct ESRI status strings (`"COMPLETED"` / `"PROCESSING"`) instead of the geoprocessing-task strings (`esriJobSucceeded` / `esriJobFailed`) that were previously used and caused the polling loop to never exit.
- When an async `applyEdits` job completes, the operation now follows the `resultUrl` returned in the status body to fetch the actual edit results (`addResults`, `updateResults`, `deleteResults`). Previously the status body itself was parsed as the result, which always produced empty result sets.
- Async polling loop is now bounded by `anyio.fail_after`; previously it could spin indefinitely if the server never returned a terminal status.

[Unreleased]: https://github.com/cityofboulder/archibald/compare/v1.7.1...HEAD
[1.7.1]: https://github.com/cityofboulder/archibald/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/cityofboulder/archibald/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/cityofboulder/archibald/compare/v1.5.1...v1.6.0
[1.5.1]: https://github.com/cityofboulder/archibald/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/cityofboulder/archibald/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/cityofboulder/archibald/compare/v1.3.1...v1.4.0
[1.3.1]: https://github.com/cityofboulder/archibald/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/cityofboulder/archibald/compare/v1.2.6...v1.3.0
[1.2.6]: https://github.com/cityofboulder/archibald/compare/v1.2.5...v1.2.6
[1.2.5]: https://github.com/cityofboulder/archibald/compare/v1.2.4...v1.2.5
[1.2.4]: https://github.com/cityofboulder/archibald/compare/v1.2.3...v1.2.4
[1.2.3]: https://github.com/cityofboulder/archibald/compare/v1.2.2...v1.2.3
[1.2.2]: https://github.com/cityofboulder/archibald/compare/v1.2.2...v1.2.1
[1.2.1]: https://github.com/cityofboulder/archibald/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/cityofboulder/archibald/compare/v1.1.4...v1.2.0
[1.1.4]: https://github.com/cityofboulder/archibald/compare/v1.1.3...v1.1.4
[1.1.3]: https://github.com/cityofboulder/archibald/compare/v1.1.2...v1.1.3
[1.1.2]: https://github.com/cityofboulder/archibald/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/cityofboulder/archibald/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/cityofboulder/archibald/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/cityofboulder/archibald/releases/tag/v1.0.0