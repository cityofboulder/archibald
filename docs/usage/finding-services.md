# Finding services

There are three ways to a service or layer, depending on what you start with: its URL, a portal item, or the server it's on.

## From a URL

`Service.from_url()` and `Layer.from_url()` take an absolute REST URL, such as one copied from a browser. A query string or fragment is ignored, including a token, since requests authenticate through the client.

```python
service = arc.Service.from_url(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
)
layer = arc.Layer.from_url(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer/0"
)
```

## From a portal item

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

`layer_name` is the layer's name on the server, case-sensitive, and costs one request for the service's layers. The item's host gets the token only if the client already [trusts it](client.md#where-the-token-goes).

## From a server directory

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

If the server's host isn't one the client [sends the token to](client.md#where-the-token-goes), the listing is made without a token. This means it only shows public services, and nothing tells you the secured ones are missing.

`server.service()` opens a FeatureServer or MapServer, by its path under `rest/services` or from a `ServiceInfo`:

```python
trails = server.service("Parks/Trails/FeatureServer")

maps = [info for info in listing.services if info.type == "MapServer"]
service = server.service(maps[0])
```

The other way round, `service.server` is the server a service is on.

## Locators

A locator is a GeocodeServer, used for [geocoding](geocoding.md). Open one with `GeocodeService.from_url()`, or with `GeocodeService.from_item()` if it's a portal item.

`portal.geocoders()` lists the locators a portal offers its users:

```python
locators = await portal.geocoders()
locators.to_frame()                    # name, url and item_id, one row per locator

locator = arc.GeocodeService.from_url(client, locators.items[0].url)
```

The list can include [Esri's World geocoder](geocoding.md#esris-world-geocoder), which can cost credits.

A server can have locators that its portal doesn't list. `server.service()` doesn't open a GeocodeServer, so use the URL from the directory:

```python
listing = await server.walk()
urls = [info.url for info in listing.services if info.type == "GeocodeServer"]
locator = arc.GeocodeService.from_url(client, urls[0])
```
