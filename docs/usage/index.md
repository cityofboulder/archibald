# Usage Guide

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

## Pages

- [Client and authentication](client.md): which auth you need, which hosts get the token, and creating a client
- [Finding services](finding-services.md): from a URL, a portal item or a server directory
- [Services and layers](services-and-layers.md): `Service`, `Layer`, and the older classes they replace
- [Querying](querying.md): filters, features, counts, extents, distinct values and statistics
- [Editing](editing.md): append, upsert, sync and `apply_edits`
- [Geocoding](geocoding.md): addresses to locations and back, one at a time or in batches
- [Attachments](attachments.md): querying, adding, updating and deleting files
- [Error handling](errors.md): what each kind of error means

<script>
// The guide was one page through 1.6. Published links to its headings, such as
// usage/#upsert, are sent on to the page that has the heading now.
const moved = {
    "client": ["archieclient", "authentication", "client", "where-the-token-goes"],
    "finding-services": ["finding-services"],
    "services-and-layers": ["older-classes", "services-and-layers", "time-zones"],
    "querying": ["converting-results", "querying"],
    "editing": ["date-and-time-fields", "editing", "key-fields", "skipping-unchanged-rows", "upsert"],
    "attachments": ["attachments"]
};
const heading = location.hash.slice(1);
for (const [page, headings] of Object.entries(moved)) {
    if (headings.includes(heading)) location.replace(page + "/#" + heading);
}
</script>
