# Write record limits are unknown for most routes

Severity: low
Opened: 2026-11-22
Updated: 2026-12-08 -- caps from release 48.1 and the C# SDK docs now applied (split, or refused for the
assignment writes) on scenarios, qualifiers, saved combos, scenario lookup tables, scenario wells, projects,
embedded lookup tables, forecast configurations, ownership qualifiers, econ models, econ-model assignments,
forecasts and the 48.1 modules. Those caps come from documentation, not N+1 probes; routes still sending all
records at once are the ones neither source states a cap for. Re-count the remaining call sites before closing.
Updated: 2026-12-13 -- `directional.post_directional_surveys_batch` is split at 250 (`BATCH_WRITE_LIMIT`), a cap
measured by an N+1 probe on 2026-12-10 (251 records answer 400 `RecordCountError`).

## What happens now

`_post_items`, `_put_items` and `_patch_items` send all of `data` in one request when no `chunksize` is
given. As of 2026-12-08 the sites that pass a limit are `wells.py` (8, `POST_PATCH_PUT_LIMIT`), `typecurves.py`
(4), `forecasts.put_forecast_parameters` (caller-supplied), `production_comments.py`, and the 48.1 work: scenarios,
qualifiers, saved combos, scenario lookup tables and wells, projects, embedded lookup tables, forecast
configurations, ownership qualifiers, econ models, forecasts and the new modules. `production.py` batches
only in its `_request_batched` methods (its 12 direct calls send all records). Forecast daily and monthly volume PUTs are capped at 200 since 2026-12-08. Still sending every record at
once: those 12, the single-object calls in `wells.py`, `econ_settings.py`, `formations.py`, `shapefiles.py`,
parts of `forecasts.py`, and the inventory qualifier POST/PUT in `inventory_scenarios.py` (the 340 cap of the
regular route is not stated for them). A regex count of the sites that send everything is about 30.

## Evidence

The production-comment POST answers 400 `RecordCountError` ("Too many records in a single request. Please
split your data in batches of at most 200 records") for 201 records on POST, PUT and PATCH (dev, 2026-11-22). Until then the
helper sent any number of comments in one request. `company_models.py` passes `POST_LIMIT` and `PUT_LIMIT`
(500, from `_econ_model_base.py`) since 2026-12-08.

## Blast radius

A caller writing more records than a route accepts gets a 400 for the whole call instead of batched
requests. Nothing is written, so no data is lost; the caller must split `data` themselves.

## What would unblock it

Probe each write route on dev with N+1 fixture records (the error names the limit), record the limit as a
module constant, and pass it as `chunksize`. Start with the routes callers write in bulk: econ models,
production (the direct calls), forecast volumes and projects. A split write can leave earlier batches
applied when a later one raises (`APIBase._require_at_most` explains why the assignment routes refuse
instead); decide per route.

## Files

`src/combocurve_api_helper/base.py` (`_post_items`, `_put_items`, `_patch_items`), every module with a
write method; `src/combocurve_api_helper/_econ_model_base.py` (`POST_LIMIT`, `PUT_LIMIT`).
