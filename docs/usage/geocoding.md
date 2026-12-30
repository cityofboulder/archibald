# Geocoding

`GeocodeService` turns addresses into locations, and locations into addresses, using a locator: an ArcGIS service whose URL ends in `GeocodeServer`.

| Method | What it does |
|---|---|
| `suggest()` | Completes partly typed text |
| `find_candidates()` | Finds every place that may be one address |
| `geocode()` | Finds the best match for each of many addresses |
| `reverse_geocode()` | Finds the address at or near each point |

## Opening a locator

```python
locator = arc.GeocodeService.from_url(
    client, "https://gis.example.com/server/rest/services/City/GeocodeServer"
)
```

If you don't have a URL, a portal or a server can [list its locators](finding-services.md#locators).

Locators differ in what they can do and which names they use. These methods read that from the locator:

```python
await locator.geocode_capabilities()   # which of the four methods it supports
await locator.address_fields()         # the parts of an address it accepts
await locator.candidate_fields()       # the attributes it can return
await locator.categories()             # the kinds of place it can limit a search to
```

A method the locator doesn't support raises `ServiceCapabilityError` before sending a request.

## Suggestions

`suggest()` completes text as someone types. Pass the suggestion they pick to `find_candidates()`, with its `magic_key`, to get its location:

```python
found = await locator.suggest("1777 Broadw")
[s.text for s in found.suggestions]
# ['1777 BROADWAY, BOULDER, CO, 80302', '1777 S BROADWAY, BOULDER, CO, 80305']

choice = found.suggestions[0]
result = await locator.find_candidates(choice.text, magic_key=choice.magic_key)
```

## One address

`find_candidates()` takes an address on one line, or a dict of the locator's address fields:

```python
result = await locator.find_candidates("1777 Broadway, Boulder", out_sr=4326)
result = await locator.find_candidates({"Address": "1777 Broadway", "Postal": "80302"})

result.candidates            # every candidate, usually best first
result.to_frame()            # one row per candidate
result.to_geodataframe()     # the same, with a point geometry
```

A high score doesn't always mean a precise location: a whole street or city can score 100. Check `address_type`, which says what kind of place matched:

```python
exact = result.filter(address_type=["PointAddress", "Subaddress"])
```

`min_score` leaves out candidates that score lower. `search_extent`, `category` and `country_code` limit where and what to search, and `location` prefers candidates near a point.

## Many addresses

`geocode()` takes a list, a Series or a DataFrame, and returns one item per row, in the same order. For a DataFrame, name the column that holds the whole address, or map the columns that hold its parts to the locator's address fields:

```python
result = await locator.geocode(df, address_column="address", out_fields=["Addr_type"])
result = await locator.geocode(df, field_map={"street": "Address", "zip": "Postal"})
```

`to_frame()` puts the answers beside your own columns:

```python
result.to_frame()[["permit", "_geocode_status", "_geocode_address", "_geocode_score"]]
#   permit _geocode_status                   _geocode_address  _geocode_score
# 0    A-1         matched  1777 BROADWAY, BOULDER, CO, 80302          100.00
# 1    A-2        screened                               <NA>             NaN
# 2    A-3       unmatched                               <NA>             NaN
```

`to_geodataframe()` adds the locations, in a column named `_geocode_geometry`.

Each row has one of these statuses:

| Status | Meaning |
|---|---|
| `matched` | The locator found the address |
| `tied` | It found several places that score the same, and this is the first. It can still be the right one, so check these rows rather than dropping them. |
| `low_score` | The match scores below `min_score`. Its data is kept. |
| `unmatched` | The locator found nothing |
| `screened` | archibald didn't send it; see [Screening addresses](#screening-addresses) |
| `failed` | The request failed; see [When a request fails](#when-a-request-fails) |

`filter()` picks out rows by status, score, address type or any attribute:

```python
to_check = result.filter(statuses=["tied", "low_score", "unmatched"]).to_frame()
```

Addresses are sent in batches of the size the locator suggests. Repeated addresses are sent once, and the answer is copied to each of their rows; `dedupe=False` sends them all.

By default the locator returns every attribute it has, which can be over 50 per address. For large inputs, name the ones you need in `out_fields`.

## Screening addresses

Some values are never worth sending. `screen` names the rules that hold an address back:

| Rule | Holds back | Lets through |
|---|---|---|
| `empty` | Blank and missing addresses | |
| `po_box` | PO boxes and other mail-only addresses | |
| `numeric_only` | Text that is only a number | ZIP codes |
| `alpha_only` | Text without a number | Intersections, such as "Broadway & Canyon" |

Only `empty` is on unless you ask for more, because the others can hold back an address that the locator would have matched.

```python
result = await locator.geocode(addresses, screen=["empty", "po_box"])
result.filter(screen_rules="po_box").to_frame()
```

In `geocode()`, an address that is held back gets the status `screened`, with the reason. In `find_candidates()`, it raises `ScreenedAddressError`.

## Reverse geocoding

`reverse_geocode()` takes one point, or a list, GeoSeries or GeoDataFrame of them. Shapely points don't carry a spatial reference, so give it in `in_sr`; a GeoDataFrame with a CRS doesn't need it.

```python
from shapely.geometry import Point

result = await locator.reverse_geocode(Point(-105.279772, 40.015360), in_sr=4326)
result.items[0].address
# '1777 BROADWAY, BOULDER, CO, 80302'

result = await locator.reverse_geocode(gdf)
result.to_frame()
```

A point with no address nearby is `unmatched`, and a missing point is `screened`.

`feature_types` limits what to look for. Name one type to search farthest: a locator looks much less far for each when you name several. See [Option values](#feature_types) for the types.

```python
await locator.reverse_geocode(point, in_sr=4326, feature_types="street_intersection")
```

Each point is a request of its own, so large inputs take time: 10,000 points can take 3 to 4 minutes.

## When a request fails

`geocode()` and `reverse_geocode()` don't raise when a request fails, so that one bad request doesn't lose the other answers. Its rows get the status `failed` instead, with the error. This includes a missing token or permission, which fails every row. Check `has_failures` before using the result:

```python
if result.has_failures:
    failed = result.filter(statuses="failed")
    print(failed.items[0].error)

    # Send only those rows again
    rows = failed.to_frame(include_metadata=False)
    retried = await locator.geocode(rows, address_column="address")
```

`suggest()` and `find_candidates()` send one request, and raise if it fails.

## Querying near a result

An item's location goes straight into a [spatial filter](querying.md#spatial-filters):

```python
item = result.items[0]
if item.status == "matched":
    nearby = await layer.query(
        geometry=item.to_shapely(), in_sr=item.crs, distance=50, units="meters"
    )
```

`to_shapely()` raises `MissingGeometryError` for an item without a location.

## Option values

These options take fixed names. Any other value raises `InvalidParameterError`, with the valid names in the message. Each set of names is also exported as a type, such as `arc.LocationType`, for use in your own type hints. A locator can ignore an option it doesn't use.

### `location_type`

Where to place a match. Taken by `find_candidates()`, `geocode()` and `reverse_geocode()`. Type: `arc.LocationType`.

| Value | Meaning |
|---|---|
| `"rooftop"` | On the building. This is Esri's default. |
| `"street"` | On the street, at the entrance to the property |

### `preferred_label_values`

Which city and street names to use in the addresses returned, when a place has more than one. Taken by `find_candidates()`, `geocode()` and `reverse_geocode()`. Type: `arc.PreferredLabel`.

| Value | Meaning |
|---|---|
| `"postal_city"` | The city used for mail |
| `"local_city"` | The city the address is in |
| `"matched_city"` | The city in your input, if it's one of the address's city names |
| `"primary_street"` | The street's main name, even if your input used another |
| `"matched_street"` | The street name in your input, if it's one of the street's names |

Pass one city value, one street value, or one of each: `["matched_city", "primary_street"]`.

`suggest()` has `preferred_label_value` instead, which takes only `"postal_city"` or `"local_city"`.

### `feature_types`

What kinds of place to look for. Taken by `reverse_geocode()`. Type: `arc.LocatorFeatureType`.

| Value | Meaning | Esri's name |
|---|---|---|
| `"point_address"` | A house or building with its own point | `PointAddress` |
| `"subaddress"` | A unit within a building, such as an apartment | `Subaddress` |
| `"parcel"` | A parcel of land. Esri's World geocoder doesn't have these. | `Parcel` |
| `"street_address"` | A house number placed by its position in the street's number range | `StreetAddress` |
| `"street_intersection"` | Where streets cross. Found only when you ask for it. | `StreetInt` |
| `"street_name"` | A street, without a house number. Found only when you ask for it. | `StreetName` |
| `"distance_marker"` | A distance along a street, such as a mile marker | `DistanceMarker` |
| `"poi"` | A point of interest, such as a business or landmark | `POI` |
| `"locality"` | A populated place, such as a city or neighborhood | `Locality` |
| `"postal"` | A postal code | `Postal` |

The options take the names on the left. A result's `address_type` holds Esri's names, so use those in `filter(address_type=...)`.

### `screen`

Which addresses to hold back. Taken by `find_candidates()` and `geocode()`. Type: `arc.ScreenRule`. The rules are listed under [Screening addresses](#screening-addresses).

### `statuses`

Which rows `filter()` keeps from a result. The values for `geocode()` are listed under [Many addresses](#many-addresses). Type: `arc.GeocodeStatus`. Results of `reverse_geocode()` use only `"matched"`, `"unmatched"`, `"screened"` and `"failed"`. Type: `arc.ReverseGeocodeStatus`.

## Esri's World geocoder

Esri's own locator covers the whole world. It works like any other, but World can cost ArcGIS Online credits, and Esri limits when you may [store World's results](#storing-results-from-world).

```python
auth = arc.PortalTokenAuth(
    "your_username", "your_password", portal_url="https://myorg.maps.arcgis.com"
)
async with arc.Client(auth) as client:
    world = arc.GeocodeService.from_url(
        client, "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer"
    )
    result = await world.geocode(["1777 Broadway, Boulder, CO"])
```

### Signing in to World

For World, `geocode()` needs a token from an account that is allowed to geocode. So does any World request with `for_storage=True`. Other World requests work without a token.

| Error code | Meaning |
|---|---|
| 499 | No token was sent |
| 403 | The account isn't allowed to do this |

In `geocode()` and `reverse_geocode()`, these are [failed rows](#when-a-request-fails), not exceptions.

### Credits for World

Esri decides which World requests cost credits, and can change it. See [Understand credits](https://doc.arcgis.com/en/arcgis-online/administer/credits.htm) for what it charges now. Every address or point sent to World can count, so leave `dedupe` on.

`geocode()`, `find_candidates()` and `reverse_geocode()` warn before sending anything to World. `suggest()` doesn't.

```
UserWarning: This may use ArcGIS Online credits: sending 18 addresses to Esri's World geocoder.
```

To hide the warning, or to turn it into an error that stops the request:

```python
import warnings

message = "This may use ArcGIS Online credits"
warnings.filterwarnings("ignore", message=message)   # either hide it
warnings.filterwarnings("error", message=message)    # or raise it, and send nothing
```

`await locator.is_world_locator()` tells you whether a locator is World.

### Storing results from World

This section applies only to Esri's World geocoder. Other locators ignore `for_storage`.

For World, whether you may store the results of `find_candidates()` and `reverse_geocode()` depends on `for_storage`:

| World request | What Esri's terms allow |
|---|---|
| `for_storage=True` | You may store the results, such as in a database or a file. |
| `for_storage=False`, the default | You may not store the results. You may show them temporarily, such as on a map. |

See [`forStorage`](https://developers.arcgis.com/rest/geocode/find-address-candidates/) in Esri's reference.

```python
result = await world.reverse_geocode(points, in_sr=4326, for_storage=True)
```

For World, `geocode()` has no such option. Esri describes [batch geocoding](https://developers.arcgis.com/documentation/mapping-and-location-services/geocoding/batch-geocoding/) with World as a way to get addresses "that can be saved for future use", but doesn't spell out the terms for storing them. Check with Esri before you store World results from `geocode()`.

### Getting good matches from World

- Include a city, or pass a `search_extent`. "1777 Broadway" alone can match a street in any state.
- For the street address nearest a point, pass `feature_types="point_address"` to `reverse_geocode()`. Otherwise World prefers named places: a point at a city hall gives the building's name.
