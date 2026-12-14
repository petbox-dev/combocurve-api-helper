# Write and filter inputs are checked at some sites only

Severity: low
Opened: 2026-11-22
Updated: 2026-12-08 -- a write with a `chunksize` and an empty `data` now raises in `_request_items_pages_chunks`
(the first bullet below still holds for the writes without a `chunksize`); the blank-filter delete below is
the larger find of the 3.4.0 `/code-fix` run.

## What happens now

Pre-existing gaps found by the code-fix run on the missing-api-routes branch (2026-11-22):

- An empty `data` list is refused (`_require_records` / `_records_from`) at about 16 write sites; about 55
  other POST/PUT/PATCH methods (wells, production, forecasts, scenarios, type curves, econ models) pass `[]`
  to the transport, which then sends the request with no body.
- **A blank filter widens a delete.** `_require_any_filter` drops an empty value, so
  `delete_project_wells(chosen_id='', data_source='X')` and `delete_company_wells(chosen_id='', data_source='X')`
  send `?dataSource=X` alone (company-wide for the second), `delete_scenarios(scenario_name='Base', scenario_id='')`
  sends `?name=Base`, and `delete_type_curves` has the same shape. `delete_project_proposed_wells` and
  `_qualifier_delete_filters` refuse a blank value instead. `tests/test_require_any_filter.py` pins the drop. It
  predates 3.4.0 (the code is byte-identical at `d169ee9`); refusing a blank changes shipped behaviour, so it
  waits for a decision and for the wells routes' contract (is `dataSource` alone a valid selector?).
- `_require_any_filter` treats a whitespace-only id as a value, so `delete_scenarios(id='  ')`,
  `delete_type_curves(id='  ')`, the wells deletes and `delete_*_productions(well_id='  ')` send it, while
  `_require_id_sequence` and `_split_ids` refuse it.
- `_require_assignment_delete` checks the wells of each record but not `model` / `qualifierName`.
- A single dict passed to `post_directional_surveys_batch` (typed `ItemList`) is sent as its key names.

- `_request_items_pages_chunks` with an explicit `chunksize=0` and non-empty `data` sends a body-less request
  (`_request_batched` refuses a `chunksize` below 1 since 2026-11-22).
- Blank and padded ids on the by-type assignment DELETE (2026-12-13): `delete_econ_model_assignments_by_type_by_id`
  checks `scenario_id.strip()` but sends the unstripped value (`scenarioId=%20sc%20`), while
  `unassign_scenario_general_options_model` sends it stripped (`APIBase._require_nonblank_id`). The url check
  `_refuse_delete_of_a_blank_id` is one more blank-id form.
- `typecurves._request_one_item` and `APIBase._send_for_item` are two single-object helpers; both now return
  `{}` for an empty success body, but they differ on a list body.

## What is unverified

Whether the server reads a body-less write, a blank id or a blank qualifier as unfiltered.

## What would unblock it

Move the empty-`data` refusal into `_request_items_pages_chunks` for non-DELETE methods (with an explicit
body-less POST for `econ_runs.post_econ_run_monthly_export`), and use one blank-id predicate in
`_require_any_filter`, `production._delete_filters`, `_require_id_sequence` and `_split_ids`.

## Files

`src/combocurve_api_helper/base.py`, `production.py`, `wells.py`, `scenarios.py`, `typecurves.py`,
`directional.py`
