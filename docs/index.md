# archibald

An async-first Python client for interacting with ESRI ArcGIS REST APIs, designed around a dataframe-first approach for seamless analysis with `pandas` and `geopandas`.

[![PyPI](https://img.shields.io/pypi/v/archibald.svg)](https://pypi.org/project/archibald/)
[![Python](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
![License](https://img.shields.io/badge/license-MIT-green.svg)

## Installation

```bash
pip install archibald
```

Or with `uv`:

```bash
uv add archibald
```

## Quick Start

```python
import archibald as arc

auth = arc.PortalTokenAuth("your_username", "your_password")  # ArcGIS Online

async with arc.Client(auth) as client:
    layer = arc.Layer.from_url(
        client,
        "https://services.arcgis.com/myOrg/arcgis/rest/services/MyService/FeatureServer/0",
    )

    result = await layer.query("1=1")
    df = result.to_frame()
    gdf = result.to_geodataframe()
```

The [Usage Guide](usage/index.md) walks through the rest:

- [Authentication](usage/client.md#authentication): which auth you need, and which hosts get the token
- [Finding services](usage/finding-services.md): from a URL, a portal item or a server directory
- [Services and layers](usage/services-and-layers.md): `Service`, `Layer`, and the older classes they replace
- [Querying](usage/querying.md), [Editing](usage/editing.md) and [Attachments](usage/attachments.md)
- [Geocoding](usage/geocoding.md): addresses to locations and back

Or jump straight to the [API Reference](api/client.md).
