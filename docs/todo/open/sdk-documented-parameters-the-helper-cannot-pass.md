# SDK-documented parameters the helper cannot pass

Severity: low
Opened: 2026-12-08

## What happens now

A comparison with ComboCurve's C# SDK docs (<https://csharp.devs.combocurve.com/>, read 2026-12-08 and
2026-12-14) found parameters and page sizes the SDK documents and the helper did not expose or used
conservatively. Since 2026-12-14 the helper passes every one of them. What is left is live evidence for the
parameters that only a write can show, and one SDK statement no dev object could show.

## Done 2026-12-14 (verified by read-only GETs on dev; Provenance comments carry the answers)

- `get_users_roles`: `take` 25 (its 200 answered 400, so every call failed); `filters` `userId`, `email`,
  `project`, `role` each accepted and narrowing.
- Forecast wells `take` 1,000; production-taxes lists (project and company) `take` 5,000; monthly econ results
  `take` 1,000 with `combo_name`, `start_date`, `end_date`; monthly export read `take` 2,000 (range check of the
  route, read on an export id that does not exist).
- `expiration_hours` (1 to 24, checked locally) on the four `get_export_*_by_job_id` reads and the four
  `wait_for_export_*` methods. The range was verified; the url lifetime it sets is SDK-documented only.

## Done 2026-12-14, documented by the SDK, not verified live (each needs a write on dev)

- `incremental_index` on the econ-model assignment DELETE (`delete_<type>_assignments_by_id`).
- `combo_name`, `date`, `well` on `post_econ_run_monthly_export` (sent as query keys, as the SDK signature has no
  body).
- `delete_scenarios`: lists of names and ids (repeated keys, at most 100 each).
- `delete_forecast_by_id(delete_type_curves=...)`; the SDK has `deleteTypeCurves` on that route only.
- `post_forecast_run(settings=...)`; 409 and 429 in the `post_forecast_run` and `post_scenario_run` docstrings.

## Done 2026-12-14, documented by the SDK, not verified live (needs a dev run with no one-liners, not a write)

- `get_econ_runs` / `get_econ_run_by_id` give `comboNames: []` for a run whose combo-names read answers 404
  (a 404 naming `EconRunNotFoundError` still raises). See item 3 below.

## Still open (the outside fact each needs)

1. **`qualifierName` on the econ-model assignment DELETE.** The SDK says it is required except for
   `general_options`; the helper allows `qualifier_name=None`. Needs: a dev DELETE with no `qualifierName` on a
   throwaway assignment in two qualifiers, to see a 400 or the count of rows removed.
2. **Write-side parameters above.** Needs one dev run of each: an assignment on an incremental row cleared with
   `incrementalIndex`; a monthly export POST with `comboName` / `well` and a read of its row count; a scenario
   DELETE with two repeated `name` keys on throwaway scenarios; a forecast DELETE with `deleteTypeCurves=true` on a
   throwaway forecast with a type curve; a forecast run with `settings` only.
3. **Combo-names 404 for a run with no one-liners.** Both dev runs had one-liners (2026-12-14); a run id that does
   not exist answers 404 `EconRunNotFoundError`. Needs: a failed or cleared run on dev.

## Documented differences that are deliberate (do not "fix")

- Econ-model assignment route `{econName}`: the SDK lists snake_case values; the helper sends the kebab
  `route`, verified live (CLAUDE.md, the FluidModel canary).
- Production `take` 20,000 and company wells `take` 1,000: the SDK says 1-200, but the server accepted both
  on dev (2026-12-08), while an out-of-range `take` is a 400 on routes that check it.
- Export job id that does not exist: the SDK says 404; dev answers 200 with `failed` (2026-11-22, again
  2026-12-14).

## Files

`_econ_model_base.py`, `scripts/generate_model_methods.py`, `econ_runs.py`, `scenarios.py`, `forecasts.py`,
`exports.py`, `root.py`, `company_models.py`; tests in `tests/test_sdk_documented_parameters.py`.
