# Decisions pending from the route and TODO pass

Closed: 2026-12-14 -- settled by: the last open item is done: `_get_items_iterator` emits a `DeprecationWarning` (via `warn_deprecated`, attributed to the caller, on the first read so it stays lazy; removed in a 3.x release, not before 2027-01-31); `econ_runs.get_stream_econ_run_monthly_export`, its one caller in `src/`, reads through `iter_pages`; the downstream MCP server calls only `iter_pages` (grep of its tracked files, 2026-12-14)
If this was wrong, you will see: a `DeprecationWarning` naming `_get_items_iterator` in the MCP server's test run or logs (a call site that still uses it), or a warning raised from inside this package (a call left in `src/`)

Severity: medium
Opened: 2026-11-21

The 2026-11-21 pass wrapped every published route and settled most open items. The maintainer then told the
lead to carry out every recommendation (2026-11-21). This file records what was done and what still needs the
maintainer. Close it when the "Still open" list is empty.

## Done (recommendations carried out, 2026-11-21)

1. **Project-scoped root volumes:** client-side per-forecast fallback in `get_root_forecast_*_volumes`, with
   a count check that raises `RuntimeError` on a mismatch; verified exact on dev (3,983 rows monthly and daily,
   24,798 rows monthly). The support report is drafted (see Still open). The item stays open, at medium, until
   ComboCurve fixes the route.
2. **Public page iterator:** `APIBase.iter_pages`; `_get_items_iterator` delegates to it with no warning.
   `list-getters-hold-the-full-result-in-memory` is closed.
3. **Production comments on a tenant:** the request to ComboCurve is drafted (see Still open).
4. **Collapsed docstring arrays:** accepted and documented in CLAUDE.md;
   `docstring-freshness-check-tolerates-unsourced-markers` is closed.
5. **Read-only production scan for migrated v1 normalizations:** done (744 GETs, no writes; 526 type curves).
   It found 12 migrated `linear`, `power_law_fit` or `eur_and_peak` curves but no v1 definition to pair them
   with, so no mapping was written. Findings are in `v1-type-curve-normalizations-are-not-written-to-v2`.
6. **mypy `deprecated` error code:** left off (recommendation B). The typing test pins the overload.
7. **`filters` on `get_scenario_econ_model_assignments`:** deferred until a caller needs it (recommendation).
   The url builder already takes a repeated `wellId` (100 per request, live).
8. **Unassign of more than 100 wells:** refused locally, not split (recommendation kept).
9. **v1 normalization mapping:** closed as won't-do (maintainer decision);
   `v1-type-curve-normalizations-are-not-written-to-v2` is in `closed/`.
10. **ComboCurve requests sent (2026-11-22, by the maintainer):** the project-scoped root volume bug report
   (`docs/local/2026-11-21-combocurve-bug-report-project-scoped-root-volumes.md`) and the request to enable
   production comments on the dev tenant (`docs/local/2026-11-21-combocurve-request-enable-production-comments.md`).
   Their follow-ups live in `project-scoped-root-volumes-repeat-and-drop-rows` and
   `production-comment-routes-are-unverified-live` (closed 2026-11-22: enabled on dev and verified).
11. **Package index skill:** its dependents list now names all seven packages and the scripts that use the
   helper (edited in the skills repo; not committed).

## Still open

None. The last item, the deprecation of `_get_items_iterator`, was done on 2026-12-14: the MCP server had moved to
`iter_pages` (its `tools/context.py` and every test fake), so the warning was started.
