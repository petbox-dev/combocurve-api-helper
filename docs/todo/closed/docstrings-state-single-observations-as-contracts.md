# Docstrings state single observations as contracts

Closed: 2026-12-14 -- settled by: the rule is in `CLAUDE.md` (a docstring keeps the date-free scope of its evidence; the date and probe details stay in the `# Provenance:` comment); a date-free qualifier restored at every site listed, a sweep of production.py, and the minor items fixed
If this was wrong, you will see: a `help()` text that states one observation as a contract, or a docstring that says more than the `# Provenance:` comment above it records

Severity: low
Opened: 2026-12-13

## What happens now

The sweep that moved live-test provenance from docstrings into `# Provenance:` comments (commit 5f523da and the
follow-up edits) also moved the scope qualifier ("for one well", "on every project checked", "at project scope
only") out of several public docstrings. `help()` now presents one observation as the route's contract. Found by the
`/code-fix` run of 2026-12-13 (Phase 4); the clearest case is wrong against its own Provenance comment:

- `exports.py` `get_export_econ_monthly_by_job_id`: "The job reads `pending`, then `complete`"; the Provenance above
  it records that a second export of the same run read `complete` at the first poll.
- `exports.py` `get_export_forecast_parameters_by_job_id`, `get_export_forecast_volumes_by_job_id` (one well),
  `post_export_forecast_volumes` ("within seconds").
- `root.py` `count_root_forecast_daily_volumes` / `count_root_forecast_monthly_volumes`: "the count is right"; the
  evidence is every project examined on one tenant.
- `embedded_lookup_tables.py` `delete_company_embedded_lookup_table_by_id`: states a fact its Provenance says was
  not probed at company scope.
- `well_calcs.py` run status sequence; `forecasts.py` `get_forecast_outputs` (`slopeValue`, 3,695 outputs);
  `shapefiles.py` class docstring (name filter, winding order).

Minor items from the same review: `InventoryPlans` class docstring has no "not verified live" sentence (its siblings
do); `embedded_lookup_tables.py:11` points at a docstring note that no longer exists; `normalization_for_put` no
longer says the `1_to_1` drop is defensive; typical job durations (the guide for `timeout_seconds`) are now only in
comments; `scenarios.put_scenario_lookup_table_assignments` Provenance does not name the `ForecastNotFound` refusal.

## What would unblock it

A rule, then the edits: the scope qualifier stays in the docstring (without the date); only the date and the probe
details move to the Provenance comment. Write it in `CLAUDE.md` with the `# Provenance:` convention, which is not
recorded there yet, then restore a date-free qualifier at each site above.

## Files

`src/combocurve_api_helper/exports.py`, `root.py`, `embedded_lookup_tables.py`, `well_calcs.py`, `forecasts.py`,
`shapefiles.py`, `inventory_plans.py`, `type_curve_conversions.py`, `scenarios.py`; `CLAUDE.md`.
