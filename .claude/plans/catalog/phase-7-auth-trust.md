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

## Later: a token URL from `rest/info` (user's idea, not scheduled)

Belongs with the deferred `UserTokenAuth(token_url=)`. A password is at stake, not a token that
expires. Proposed rule: use a reported token URL without asking only if it is `https` and on the
same host as a server URL the user configured; anything else raises and shows the URL, for a
person to pass as `token_url=`. Never start from a URL that came from data (item `url`, tool
argument). Covers `maps.bouldercounty.org`. C9 rejected deriving it without such a rule. The
standalone value needs `generateToken` appended (finding 3).
