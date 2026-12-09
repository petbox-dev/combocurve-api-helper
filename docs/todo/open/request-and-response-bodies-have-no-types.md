# Request and response bodies have no types

Severity: low
Opened: 2026-12-08

## What happens now

Every endpoint method takes and returns `Item` / `ItemList` (`dict[str, JsonValue]`). Nothing tells a caller
or `mypy` which keys a request body needs or which keys a response carries; the docstring examples (generated
from the Postman collection with spoofed values) are the only description.

## Proposal

Generate `TypedDict`s for request and response bodies from ComboCurve's OpenAPI spec and use them under the
hand-written methods (to build and check payloads, and in the internal helpers). Public methods keep
returning `Item` / `ItemList`, so this is not a breaking change. Like the other generators, the output gets
a freshness test and is excluded from the ruff formatter only.

## Evidence on the spec (checked 2026-12-08)

- The spec the repo knows, `storage.googleapis.com/beta-combocurve-api-docs/openapi-spec.yaml`, is Swagger
  2.0 (not OpenAPI 3), `Last-Modified: 2025-04-30`. It has 328 operations; the Postman collection has 546.
  219 collection operations are missing from it (40 inventory, 24 v2 type curves, 19 scenario, 10 shapefile,
  9+6 formation, 16 production comment, 14 econ settings, 12 embedded lookup table, 8 v2 export, 4 well
  calcs, and more). It has none of the 48.1 operations. One operation is only in the spec
  (`DELETE /v1/projects/{id}/scenarios/head`).
- ComboCurve's C# SDK (<https://csharp.devs.combocurve.com/>) covers proposed wells, inventory plans and
  inventory scenarios (48.1 release note), so it is not generated from this file. Its docs site is
  generated pages only (about 60 API classes, parameter tables, model pages). The source repository the
  site and a 2022 forum post point to, `github.com/insidepetroleum/combocurve-client-csharp`, answers 404, and
  no NuGet package name was found (checked 2026-12-08). So the spec behind the SDK is not published as far
  as found; its model pages (e.g. `WellCalcsRunRequest.html`) are the only machine-adjacent schema source.

## What would unblock it

1. Ask ComboCurve whether they publish the spec the C# SDK is generated from (an OpenAPI 3 file, or the
   SDK source). A spec that lags the collection by 219 operations cannot be the source, and scraping the SDK
   model pages is a last resort.
2. Measure how far that spec lags the collection (same comparison as above) and whether its schemas mark
   required fields and nullability correctly (spot-check against live-verified quirks in CLAUDE.md).
3. Design: where the types live (one generated module, or one per group), how `Optional`/`Union` are spelled
   at the 3.9 floor (a `TypedDict` is evaluated at runtime), `NotRequired` from `typing_extensions`, and
   how a request type is used without changing a public signature.

## Files

`src/combocurve_api_helper/base.py` (`Item`, `ItemList`, `JsonValue`), `scripts/` (a new generator),
`scripts/codegen.sh` / `codegen.ps1`, `pyproject.toml` (`[tool.ruff.format] exclude`).
Related: [openapi-spec-and-helper-drift-is-not-checked](openapi-spec-and-helper-drift-is-not-checked.md).
