# Catalog Phase 7: Auth and trust (`feat/catalog-trust`)

Detail for 7.4; 7.1-7.3 are in the overview (C16 and the progress log).

## 7.4 discovery (2026-12-14, anonymous)

Script `discovery/catalog/rest_info.py`, capture `discovery/catalog/raw/rest_info.json`.
URL: everything before `/rest/`, plus `/rest/info?f=json`.

| Server | `owningSystemUrl` | `authInfo.tokenServicesUrl` | Other |
|---|---|---|---|
| City federated (`ags_svr2`, `ags_host`) | `https://gis.bouldercolorado.gov/portal` | `.../portal/sharing/rest/generateToken` | 11.5 |
| AGOL hosted (`services.arcgis.com/{org}/arcgis`) | `https://www.arcgis.com` | `https://www.arcgis.com/sharing/generateToken` | `owningTenant` = org id |
| AGOL geocoder | `https://www.arcgis.com` | `.../sharing/rest/generateToken` | no `owningTenant` |
| Standalone (`maps.bouldercounty.org`, `sampleserver6`) | absent | `{server}/arcgis/tokens/` | `shortLivedTokenValidity` 60 |
| Unsecured (`services.arcgisonline.com`) | absent | absent | `isTokenBasedSecurity` false |
| Portal (`/sharing/rest/info`; city and AGOL) | itself | its own `generateToken` | no version |

1. The endpoint answered anonymously on every server, including one whose folder answers 499.
2. The three C11 cases can be told apart: an owner (federated), no owner but a token URL
   (standalone), neither (unsecured).
3. A standalone `tokenServicesUrl` is the token service root, not `generateToken`.
4. The AGOL org segment must stay: `services.arcgis.com/rest/info` gives a 400 envelope (HTTP 200).
   A host with no such page gives a 404 in HTML. Any failure must read as "no info".
5. The city's federated servers share the portal's host, so they are always trusted: an automatic
   lookup on an untrusted 498/499 would never run for them.
6. Every value is server-written text. ESRI's own error message already reaches the exception, but
   an owner URL in our sentence reads as our claim, and a hostile server can name your portal.

## 7.4 decisions

| # | Question | Status |
|---|---|---|
| T1 | Name? | **DECIDED 2026-12-14:** `ServerInfo`. `rest/info` describes the ArcGIS Server; a portal's details are `portals/self`, which `PortalInfo` should stay free for. |
| T2 | When is it fetched? | **DECIDED 2026-12-14 (user): only when asked**, `await client.server_info(url=None)`; errors stay as 7.3 left them. Revises C11. No hidden request to an untrusted server, no failure inside error handling, and the server's claims arrive as data rather than in our error text. |
| T3 | Fields? | **DECIDED 2026-12-14:** `version`, `owning_portal_url`, `owning_org_id`, `token_service_url`, `uses_tokens`; all optional, documented as unverified. |
| T4 | Default server? | **DECIDED 2026-12-14 (user): `base_url` only.** No fallback to `auth.portal_url`: a portal only describes itself, a chain hides which system answered, and `UserTokenAuth` defaults to ArcGIS Online, which would hide a missing `base_url`. |
| T5 | Is the token sent? | **DECIDED 2026-12-14: no.** the endpoint doesn't need it, and the call must work before credentials do. |

## 7.5 `ServerTokenAuth` (2026-12-14)

Replaces the idea of deriving a token URL from `rest/info`: the path is fixed, so nothing the
server reports decides where the password goes. Script `discovery/catalog/standalone_login.py`,
run on `sampleserver6` with the demo login Esri publishes for it.

7. `{server}/tokens/generateToken` exists on `maps.bouldercounty.org`, `sampleserver6` and the
   city's federated `ags_svr2` (anonymous GET answers 405).
8. It accepts the portal `generateToken` parameters and returns the same `token`/`expires`.
   Lifetime is capped (86,400 s on `sampleserver6`).
9. **A `client=referer` token is rejected (498) unless each request sends that exact `Referer`,**
   in `Authorization`, `X-Esri-Authorization` or `?token=` alike. `client=requestip` tokens need
   no header, but break if the caller's outgoing IP changes.

| # | Question | Status |
|---|---|---|
| T6 | Referer or request IP? | **DECIDED 2026-12-14:** referer, with `ServerTokenAuth` sending the header beside the token. `UserTokenAuth` is unchanged (sends none). |
| T7 | Shared code? | **DECIDED 2026-12-14:** the token machinery moves from `UserTokenAuth` into `GenerateTokenAuth` in `auth/base.py` (user), not exported. The ArcGIS Online URL and token path constants are private class attributes (user); removing the 1.x `ARCGIS_ONLINE_BASE_URL` is a `Changed` entry, no shim (user). |
| T8 | Trust? | **DECIDED 2026-12-14:** `ArcGISAuth.server_url` (None by default) joins the trusted origins, like `portal_url`. |
| T9 | `server_url` with `/rest/services`? | **DECIDED 2026-12-14 (user):** `ConfigurationError`. |
