# Error handling

## ESRI errors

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

`add_attachments()` and `update_attachments()` are an exception to this rule: retries will still happen, but `ArcGISError` will no longer be raised, instead it is captured per file and returned as a failed item in the `AttachmentsResult` (see [Attachments](attachments.md#checking-for-failures)). `geocode()` and `reverse_geocode()` do the same for each row (see [Geocoding](geocoding.md#when-a-request-fails)).

## Client errors

`ArchieClientError` and its subclasses cover configuration mistakes and invalid usage:

```python
try:
    service = arc.Service(
        client, "https://gis.example.com/server/rest/services/Address/GeocodeServer"
    )
except arc.InvalidServiceURL:
    print("Service takes a FeatureServer or MapServer path")
```

`find_candidates()` raises `ScreenedAddressError` for an address it didn't send, such as a blank one. Its `rule` and `reason` say why:

```python
try:
    result = await locator.find_candidates("PO Box 791", screen=["po_box"])
except arc.ScreenedAddressError as e:
    print(e.rule, e.reason)
```

See the [Exceptions reference](../api/exceptions.md) for the full hierarchy.
