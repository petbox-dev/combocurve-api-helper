# Write and filter inputs are checked at some sites only

Closed: 2026-12-14 -- settled by: one blank-id predicate (`APIBase._is_blank`) behind every id, name and filter check, a blank filter refused instead of dropped, ids sent stripped and names sent as given; empty `data` refused in `_request_items_pages_chunks` (except a DELETE with no `chunksize`) and in `_request_batched`, and `chunksize < 1` refused in both (monthly export sends through `_send_for_item`); assignment DELETE records checked for `model` / `qualifierName`; a dict refused by `post_directional_surveys_batch`; type curves use `_send_for_item`
If this was wrong, you will see: a `ValueError` from a call that passed a blank filter or an empty `data` on purpose and relied on it being dropped or sent with no body; or a delete by a padded name (`' Base '`) that matched nothing where it matched the stripped name before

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

## Outcome (2026-12-14)

- `APIBase._is_blank` is the predicate; `_require_nonblank_id`, `_optional_nonblank` (a value that may be
  `None`), `_require_id_sequence`, `_split_ids`, `_require_any_filter`, `production._delete_filters` and
  `_refuse_delete_of_a_blank_id` call it. The proposed-wells and production-comments deletes lost their own
  blank checks to `_require_any_filter`.
- A blank filter is refused (maintainer decision): `delete_project_wells(chosen_id='', data_source='X')` raises.
  So does a blank production-delete date, which was dropped and widened the delete to every date of the well.
  `None` is still left out.
- `_request_items_pages_chunks` refuses an empty `data` for every method but DELETE, and a `chunksize` below 1.
  The per-site `_require_records` checks in front of `_post_items` / `_put_items` / `_patch_items` were removed.
  `_request_batched` refuses an empty `data` with `ValueError` too (it sent nothing and reported a clean write).
- `typecurves._request_one_item` is gone; the type-curve mixin calls `_send_for_item` (a list body gives its
  first object when that is an object, else `{}`; a 2xx body that is not JSON gives `{}` on a write and raises
  on a read).
- Names are not ids: a scenario, type-curve, saved-combo or qualifier name is refused when blank and sent as
  given; an id and a filter value through the shared helpers are refused when blank and sent stripped; a path id
  is refused when blank on a delete (`_refuse_delete_of_a_blank_id`). A value that is not a `str` is taken as its
  `str()`.
- Tests: `tests/test_blank_inputs_and_empty_writes.py`; `tests/test_require_any_filter.py` updated.
