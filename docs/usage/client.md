# Client and authentication

## Authentication

An `ArcGISAuth` signs the requests a `Client` sends. Two places matter, and they are often on different hosts:

- **Where you sign in**: the portal (ArcGIS Online or ArcGIS Enterprise) or the standalone ArcGIS Server that holds your account. It goes on the auth.
- **Where your services are**: the ArcGIS Server that hosts them, at `https://host/.../rest/services`. It goes into each service's URL.

An ArcGIS Online account signs in at `https://www.arcgis.com` and its hosted services live on `https://services[N].arcgis.com`. An ArcGIS Enterprise account might sign in at `https://gis.example.com/portal` and find its services at `https://gis.example.com/server/rest/services`.

### Public services

Use `NoAuth` for services that need no credentials, such as most ESRI Open Data layers. It's also what a client uses when given no auth.

```python
import archibald as arc

auth = arc.NoAuth()
```

### Signing in to a portal

Use `PortalTokenAuth` for an ArcGIS Online account, or an ArcGIS Enterprise portal account. Servers federated with a portal take the portal's tokens.

```python
auth = arc.PortalTokenAuth(
    "your_username",
    "your_password",
    portal_url="https://gis.example.com/portal",  # omit for ArcGIS Online
    expiration=60,  # token lifetime in minutes; default is 60
)
```

Tokens come from the portal's `generateToken` endpoint, and are cached and refreshed before they expire.

### Signing in to a standalone server

Use `ServerTokenAuth` for an account on an ArcGIS Server that belongs to no portal. `server_url` is the part of a service URL before `/rest/services`:

```python
auth = arc.ServerTokenAuth(
    "your_username",
    "your_password",
    server_url="https://gis.example.com/arcgis",
)
```

A `server_url` that includes `/rest` raises `ConfigurationError`.

### Which one?

If you don't know whether a server belongs to a portal, ask it. `Server.info()` sends no token, so it works before you have credentials:

```python
async with arc.Client() as client:
    server = arc.Server(client, server_url="https://gis.example.com/arcgis")
    info = await server.info()

info.owning_portal_url  # "https://gis.example.com/portal", or None
info.token_service_url  # where the server says its tokens come from
```

With an `owning_portal_url`, sign in with `PortalTokenAuth(portal_url=...)` at that portal. Without one, the server is standalone: use `ServerTokenAuth`. These values are the server's own claims, which any server can make up, so confirm them with whoever runs it before sending it a password.

### Where the token goes

The client sends the token only to hosts it trusts:

- the host of the auth's `portal_url` or `server_url`;
- any `*.arcgis.com` host, over https, when one of those is on `arcgis.com`, so an ArcGIS Online sign-in reaches its hosted services.

The token never goes over http, unless the URL you configured for that host uses http. A request to any other host is sent without a token: public services still answer, and a secured one raises `TokenMissingError` with a message saying why no token was sent.

If your portal signs you in for a server on a different host, `Client` won't send that server the token. Use the 1.x `ArchieClient(base_url, auth)` with the server's `base_url` for now, and [open an issue](https://github.com/cityofboulder/archibald/issues) so `Client` gets a way to name it.

### Custom authentication

Subclass `ArcGISAuth` to implement any other token flow (OAuth, API keys, etc.):

```python
class MyAuth(arc.ArcGISAuth):
    async def get_token(self) -> str:
        # return a valid token string
        ...

    async def force_refresh(self) -> None:
        # invalidate any cache and fetch a fresh token
        ...
```

Override the `portal_url` or `server_url` property too if the tokens belong to a portal or server: the client trusts that host, and `Portal` and `Server` use it as their default.

## Client

`Client` sends every request: it adds the token, enforces the response format, refreshes expired tokens and maps ESRI errors to exceptions. Its signature is `Client(auth=None, *, ...)`, and `auth` defaults to `NoAuth()`.

Services and layers take full URLs, so the client needs no base URL: use `from_url()`, `from_item()` or `server.service()` to get one.

The other options (timeouts, concurrency limits, [batching defaults](editing.md#batching-and-server-side-async)) are in the [Client reference](../api/client.md).

### As a context manager (recommended)

The context manager ensures the underlying HTTP connection pool is properly closed:

```python
async with arc.Client(auth) as client:
    service = arc.Service.from_url(
        client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
    )
```

### Manual lifecycle

If you need to hold a client across multiple scopes, manage it manually:

```python
client = arc.Client(auth)
try:
    ...
finally:
    await client.aclose()
```

### `ArchieClient`

`ArchieClient(base_url, auth, ...)` is the 1.x client. It still works, joining service paths to `base_url` and sending its host the token, but it emits a `DeprecationWarning` and will be removed in 2.0. To move to `Client`, drop `base_url` and give each service its full URL:

```python
# 1.x
client = arc.ArchieClient("https://gis.example.com/server/rest/services", auth)
service = arc.FeatureService(client, "Parks/FeatureServer")

# Now
client = arc.Client(auth)
service = arc.Service.from_url(
    client, "https://gis.example.com/server/rest/services/Parks/FeatureServer"
)
```
