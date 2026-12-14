# TODO index

Work that is not done lives here: one document per item in `open/`, kept in `closed/` when settled.
This repo is public: no confidential project, model, well or fund names in any document.

- Never write `# TODO:` in code. Fix it now, or open a document here.
- Name the file for the problem, not the fix. The name does not change when the item closes.
- Header: `# <problem>`, `Severity: high | medium | low`, `Opened: <YYYY-MM-DD>`. No frontmatter.
- Sections as needed: what happens now, evidence, what was ruled out, blast radius, what is still
  unverified, what would unblock it, files. Target 60 lines.
- Adding a document includes adding its row below. Sort by severity, then oldest first.
- To close: move the file to `closed/`, add `Closed: <date> -- settled by: <one line>` and
  `If this was wrong, you will see: <symptom>` at the top, and move the row to `## Done`.

| Item | Opened | Severity | Summary |
|---|---|---|---|
| [type-curve-v1-wrappers-outlive-the-v1-api](open/type-curve-v1-wrappers-outlive-the-v1-api.md) | 2026-11-05 | low | `type_curves_v1_compatibility.py` stays until at least 2027-01-31; the file lists the removal steps |
| [get-well-filters-on-some-routes-are-unverified](open/get-well-filters-on-some-routes-are-unverified.md) | 2026-11-22 | low | Repeated-key form and 100 cap unverified on four GET routes' `well`/`wells` filters |
| [polling-and-connections-are-not-reused-or-backed-off](open/polling-and-connections-are-not-reused-or-backed-off.md) | 2026-11-22 | low | Read batches are still sequential (blocked on a ComboCurve read rate limit); poll backoff, per-thread Session and the pytest-free script fixed 2026-12-14 |
| [write-record-limits-are-unknown-for-most-routes](open/write-record-limits-are-unknown-for-most-routes.md) | 2026-11-22 | low | about 30 write sites still send all records in one request (production, single-object wells calls, inventory qualifiers); caps stated by 48.1 and the C# SDK docs are applied |
| [request-and-response-bodies-have-no-types](open/request-and-response-bodies-have-no-types.md) | 2026-12-08 | low | Generate TypedDicts from the OpenAPI spec under the methods; the published spec lags the collection by 219 operations |
| [general-options-assignment-follow-ups](open/general-options-assignment-follow-ups.md) | 2026-12-09 | low | Unassign route ignores its model id (report to ComboCurve drafted 2026-12-12); the other follow-ups settled 2026-12-14 |
| [sdk-documented-parameters-the-helper-cannot-pass](open/sdk-documented-parameters-the-helper-cannot-pass.md) | 2026-12-08 | low | Every SDK parameter and page size is passed since 2026-12-14; still open: live evidence for the write-side ones, the `qualifierName` rule, the combo-names 404 |
| [openapi-spec-and-helper-drift-is-not-checked](open/openapi-spec-and-helper-drift-is-not-checked.md) | 2026-12-08 | low | No check of query names, body schemas, required fields, success statuses or limits against the spec |
| [inventory-routes-are-unverified-live](open/inventory-routes-are-unverified-live.md) | 2026-12-08 | low | 48.1 inventory routes: dev answers 404; production lists and counts answer 200 but hold no data; by-id reads and writes unchecked |

## Done

| Item | Closed | Settled by |
|---|---|---|
| [decisions-pending-from-the-route-and-todo-pass](closed/decisions-pending-from-the-route-and-todo-pass.md) | 2026-12-14 | `_get_items_iterator` deprecated (warns on first read; removed in a 3.x release, not before 2027-01-31); its one caller moved to `iter_pages`; the MCP server uses only `iter_pages` |
| [batched-write-results-can-read-clean-or-be-lost](closed/batched-write-results-can-read-clean-or-be-lost.md) | 2026-12-14 | Non-envelope 2xx and 5xx writes marked may-have-applied; every chunk exception kept as a chunk failure; is_chunk_failure by status; fresh placeholders; on_progress errors raised after the batch |
| [chunked-writes-lose-earlier-envelopes-when-a-later-request-fails](closed/chunked-writes-lose-earlier-envelopes-when-a-later-request-fails.md) | 2026-12-14 | `PartialWriteError` (a subclass of the raised type) carries the earlier envelopes and `records_applied`; assignment writes still refuse above their cap |
| [write-and-filter-inputs-are-checked-at-some-sites-only](closed/write-and-filter-inputs-are-checked-at-some-sites-only.md) | 2026-12-14 | One blank-id predicate; blank filters refused, not dropped; empty writes and chunksize < 1 refused in the transport entry; assignment-delete model/qualifier checked; type curves on `_send_for_item` |
| [docstrings-state-single-observations-as-contracts](closed/docstrings-state-single-observations-as-contracts.md) | 2026-12-14 | Rule in CLAUDE.md: docstrings keep a date-free scope of their evidence, the date stays in the Provenance comment; qualifiers restored at every listed site |
| [project-scoped-root-volumes-repeat-and-drop-rows](closed/project-scoped-root-volumes-repeat-and-drop-rows.md) | 2026-12-08 | Fixed by ComboCurve 48.1 (exact on dev up to 29,333 rows); one checked project listing; `project` + `well` stays per forecast |
| [production-comment-routes-are-unverified-live](closed/production-comment-routes-are-unverified-live.md) | 2026-11-22 | Enabled on dev; all routes verified live; writes batched at 200; delete by well needs both exact dates |
| [forecast-segment-parameter-slope-on-write-is-unverified](closed/forecast-segment-parameter-slope-on-write-is-unverified.md) | 2026-11-22 | `slope` on write is the value per day; `slopeValue` refused; qEnd checked |
| [shapefile-paths-not-verified-live](closed/shapefile-paths-not-verified-live.md) | 2026-11-22 | All four paths verified live; company create without `scope` refused locally |
| [export-jobs-have-no-wait-method](closed/export-jobs-have-no-wait-method.md) | 2026-11-22 | Four `wait_for_export_*` methods on `_wait_for_job` (statuses verified live) |
| [v1-type-curve-normalizations-are-not-written-to-v2](closed/v1-type-curve-normalizations-are-not-written-to-v2.md) | 2026-11-21 | Won't do: no v1/v2 pair can be read anymore; 12 of 526 production curves affected |
| [list-getters-hold-the-full-result-in-memory](closed/list-getters-hold-the-full-result-in-memory.md) | 2026-11-21 | Public `iter_pages`; `_get_items_iterator` delegates to it |
| [docstring-freshness-check-tolerates-unsourced-markers](closed/docstring-freshness-check-tolerates-unsourced-markers.md) | 2026-11-21 | Unsourced markers fail `--check`; fetch timeout; malformed shapes exit 2; collapsed-array length gap accepted |
| [live-test-setup-is-copied-and-partly-stale](closed/live-test-setup-is-copied-and-partly-stale.md) | 2026-11-21 | Shared live setup; new live tests passed on dev |
| [type-curve-list-page-size-below-the-server-limit](closed/type-curve-list-page-size-below-the-server-limit.md) | 2026-11-21 | Type-curve list at 2,500 per page (live-verified); compatibility outputs at 1,000 |
| [url-builders-cannot-take-a-repeated-filter](closed/url-builders-cannot-take-a-repeated-filter.md) | 2026-11-21 | `QueryFilters` on repeated-key builders; both bypass sites call their builders |
| [econ-model-unassign-sends-an-empty-wells-filter](closed/econ-model-unassign-sends-an-empty-wells-filter.md) | 2026-11-21 | Blank wells refused locally; `wells` sent as repeated keys (a comma-joined value was a live 400) |
| [model-assignment-writes-do-not-enforce-the-500-record-limit](closed/model-assignment-writes-do-not-enforce-the-500-record-limit.md) | 2026-11-21 | 500-record and 25,000-`wellIds` caps enforced locally (`_require_at_most`, `_count_well_ids`) |
| [count-methods-and-list-methods-do-not-pair-everywhere](closed/count-methods-and-list-methods-do-not-pair-everywhere.md) | 2026-11-21 | `filters` added to the list methods whose GET documents the HEAD keys |
| [base-py-mixes-transport-policy-with-the-client-class](closed/base-py-mixes-transport-policy-with-the-client-class.md) | 2026-11-21 | Transport moved to `_transport.py`; `base.py` re-exports the moved names (not `_whole_chunk_failure`, `_LINK_HEADER_ENTRY`) |
| [project-custom-columns-required-argument-typed-optional](closed/project-custom-columns-required-argument-typed-optional.md) | 2026-11-21 | Overloads make the argument required to type checkers |
| [forecast-output-slope-is-now-a-sign](closed/forecast-output-slope-is-now-a-sign.md) | 2026-11-21 | Reads verified live (3,695 outputs); docstrings state the split; write side opened separately |
| [published-routes-without-a-method](closed/published-routes-without-a-method.md) | 2026-11-21 | All 502 operations accounted for (484 wrapped, 0 gap) |
| [test-transport-doubles-are-copied-per-file](closed/test-transport-doubles-are-copied-per-file.md) | 2026-11-21 | Tests on the shared doubles; route audit checks exceptions against a reviewed list |
| [v2-type-curve-routes-have-no-postman-source](closed/v2-type-curve-routes-have-no-postman-source.md) | 2026-11-12 | v2 docstring links use the collection names; slug skip removed; route-path floor 170; examples generated (large ones point to the docs page) |
| [no-test-checks-that-published-routes-are-wrapped](closed/no-test-checks-that-published-routes-are-wrapped.md) | 2026-11-12 | `tests/test_published_routes_are_wrapped.py`: call-based audit against the collection, with a reviewed `_UNWRAPPED` list |
| [directional-surveys-page-size-above-api-maximum](closed/directional-surveys-page-size-above-api-maximum.md) | 2026-11-05 | `GET_LIMIT = 100` in `directional.py` (2.7.1 and 3.0.0) |
| [request-retries-have-no-overall-deadline](closed/request-retries-have-no-overall-deadline.md) | 2026-11-05 | 600 s deadline per call across all retries; `Retry-After` capped at 120 s |
| [direct-requests-calls-bypass-timeout-and-retry](closed/direct-requests-calls-bypass-timeout-and-retry.md) | 2026-11-05 | All eight single-object call sites send through `_request_with_retry` (3.0.0; 2.7.1 on `2.x`) |
| [econ-model-csv-number-form-differs-from-cc-export](closed/econ-model-csv-number-form-differs-from-cc-export.md) | 2026-11-03 | Decided: every float-valued column writes `9.0` and reads as `float` (`float_columns`) |
| [production-taxes-rate-criteria-not-mapped](closed/production-taxes-rate-criteria-not-mapped.md) | 2026-11-03 | Rate and offset criteria, `$/month`/`$/boe` units and `null` values mapped, checked against a raw CC export; all 8,149 live models export |
| [econ-model-csv-values-unverified-against-a-raw-export](closed/econ-model-csv-values-unverified-against-a-raw-export.md) | 2026-11-03 | Dev exports show one-`btu`-at-default and company `Model Type`; `model_scope(rows)` added |
| [production-taxes-model-with-no-rows-loses-its-state](closed/production-taxes-model-with-no-rows-loses-its-state.md) | 2026-11-03 | CC's own export also writes no line for a model with no rows; the mapper matches it |
| [production-taxes-dates-period-loses-the-century](closed/production-taxes-dates-period-loses-the-century.md) | 2026-11-03 | CC exports `dates` as `MM/YYYY`; the mapper now writes and reads it (old `Mon-yy` still read) |
