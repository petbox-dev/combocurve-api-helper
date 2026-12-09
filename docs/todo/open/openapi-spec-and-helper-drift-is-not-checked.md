# OpenAPI spec and helper drift is not checked

Severity: low
Opened: 2026-12-08

## What happens now

The network tests check the helper against the Postman collection: route paths (`test_route_paths.py`),
docstring links (`test_docstring_slugs.py`), coverage (`test_published_routes_are_wrapped.py`) and example
JSON (`test_docstrings_current.py`). Nothing checks what the collection does not describe precisely:

- query parameter names a method sends against the parameters the operation declares;
- request body shape (array or single object, field names) and required fields;
- the success status the method expects (200, 201, 204, 207) against the one the operation declares;
- documented limits (records per write, `take` maximum, values per repeated filter, wells per request)
  against the constants the helper enforces.

These drifted silently before: misspelled routes through 2.1.0, the lookup-table unassign changing from 204
to 207 in 48.1, and record limits found one at a time by live 400s
([write-record-limits-are-unknown-for-most-routes](write-record-limits-are-unknown-for-most-routes.md)).

## Proposal

A network-gated test (exit codes like `generate_docstrings.py --check`: 0 current, 1 drift, 2 source
unavailable) that reads the spec and, per wrapped operation, compares what the route audit's fake transport
records (method, url, query keys, body) with the spec's parameters, request schema and responses. A reviewed
allowlist records deliberate differences (each live-verified quirk in CLAUDE.md, such as kebab `route` for
`{econName}`), so the list cannot go stale.

## What is still unverified

- Which spec to read. The published Swagger 2.0 file lags the collection by 219 operations and has none of
  the 48.1 operations (checked 2026-12-08); see
  [request-and-response-bodies-have-no-types](request-and-response-bodies-have-no-types.md).
- Whether the spec states limits in a machine-readable form (`maxItems`, `maximum`) or only in descriptions.

## Files

`tests/route_manifest.py` (the recording audit to reuse), `tests/postman_collection.py` (fetch-once pattern),
`scripts/generate_route_coverage.py`.
