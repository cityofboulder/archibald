# Attachments

Any layer with attachments can query them. Adding, updating and deleting them also needs a layer that allows [editing](editing.md).

## Checking capabilities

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

## Attachment schema

Layers with attachment support expose additional schema metadata:

```python
# Fields available on each attachment (ATT_NAME, DATA_SIZE, CONTENT_TYPE, etc.)
fields = await layer.attachment_fields()
print(fields.names)

# Crosswalk mapping camelCase response properties to ESRI attachment-table field names
props = await layer.attachment_properties()
```

## Querying attachments

Use `layer.query_attachments()` to retrieve attachment metadata. At least one feature selector — `object_ids`, `global_ids`, or `definition_expression` — is required. `object_ids` and `global_ids` are mutually exclusive.

```python
result = await layer.query_attachments(object_ids=[1, 2, 3])

# One row per attachment; parentObjectId propagated onto every row
df = result.to_frame()

# Rename columns from camelCase properties to ESRI attachment-table field names
df = result.to_frame(use_field_names=True)
```

### Filtering attachments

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

### Counting attachments

```python
# Return per-feature counts rather than full attachment rows
result = await layer.query_attachments(
    object_ids=[1, 2, 3],
    return_count_only=True,
)
count_df = result.to_frame()  # one row per feature with a count column
```

### Including URLs and metadata

```python
result = await layer.query_attachments(
    object_ids=[1],
    return_url=True,       # include download URLs
    return_metadata=True,  # include EXIF metadata when available
)
```

## Adding attachments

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

### Supported file types

ESRI only accepts a fixed set of attachment formats; see the [ESRI attachment glossary](https://developers.arcgis.com/documentation/glossary/attachment/) for the current list. `archibald` does not validate file types itself. The server decides, and a file it rejects is reported in the result rather than raised (see [Checking for failures](#checking-for-failures)), so one unsupported file never aborts the other uploads in the same call.

## Updating attachments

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

## Deleting attachments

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

## Checking for failures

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
