# Services & Layers

## Services

::: archibald.services.Service
    options:
      inherited_members: true

## Layers

::: archibald.services.Layer

## Geocoding

::: archibald.services.GeocodeService
    options:
      inherited_members: true

## Deprecated

These classes keep working in 1.x. Use `Service` for a FeatureServer or MapServer service, and
`Layer` for any of its layers or tables. `BaseLayer` is the 1.x base of `FeatureLayer` and `MapLayer`.

::: archibald.services.FeatureService

::: archibald.services.MapService

::: archibald.services.FeatureLayer

::: archibald.services.MapLayer
