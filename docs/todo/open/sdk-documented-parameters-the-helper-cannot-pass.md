# SDK-documented parameters the helper cannot pass

Severity: low
Opened: 2026-12-08

## What happens now

A comparison with ComboCurve's C# SDK docs (<https://csharp.devs.combocurve.com/>, read 2026-12-08) found
parameters and page sizes the SDK documents and the helper does not expose or uses conservatively. None
sends a wrong request; each limits what a caller can do or makes a read slower. The inconsistencies that
did break something were fixed in the 48.1 pass (qualifier delete list form, econ-model grid page size,
per-request write caps).

## Items (SDK class: what it documents; helper)

- `EconModelsAssignmentsApi`: DELETE takes `incrementalIndex`; `delete_<type>_assignments_by_id`
  (`_econ_model_base.py`) has no `incremental_index`. The SDK says `qualifierName` is required except for
  `general_options`; the helper allows `qualifier_name=None` ("every qualifier"). Unverified which is right.
- `EconRunsApi` monthly export POST takes `comboName`, `date`, `well`; `post_econ_run_monthly_export` sends
  none. Monthly export GET `take` is 1-2000 (helper 100); monthly results `take` 1-1000 (helper 200).
- `ScenariosApi` DELETE takes lists of `name` / `id` (max 100 each); `delete_scenarios` takes one of each.
- `ExportsV2Api` status GET takes `expirationHours` (1-24); `get_export_*_by_job_id` cannot pass it.
- Forecast wells: `take` 1-1000; the helper reads 200. (Forecast outputs and ARIES already read 1,000, `GET_LIMIT_OUTPUTS_ARIES`.)
- `ForecastsApi` DELETE takes `deleteTypeCurves`; not checked against `delete_forecast*`.
- `ScenarioRunApi`: 409 (a run in progress) and 429 (too many runs) documented; no special handling.

## Documented differences that are deliberate (do not "fix")

- Econ-model assignment route `{econName}`: the SDK lists snake_case values; the helper sends the kebab
  `route`, verified live (CLAUDE.md, the FluidModel canary).
- Production `take` 20,000 and company wells `take` 1,000: the SDK says 1-200, but the server accepted both
  on dev (2026-12-08), while an out-of-range `take` is a 400 on routes that check it.
- Export job id that does not exist: the SDK says 404; dev answers 200 with `failed` (2026-11-22).

## What would unblock it

Each item is a small method change plus an offline test; check each new parameter live on dev before
documenting it as verified.

## Files

`_econ_model_base.py`, `econ_runs.py`, `scenarios.py`, `exports.py`, `forecasts.py`.
