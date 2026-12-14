# General-options assignment: follow-ups from the first /code-fix run

Severity: low
Opened: 2026-12-09
Updated: 2026-12-14 -- the other follow-ups are settled (see below); only the unassign behavior waits for ComboCurve.

## What happens now

**The unassign route ignores its model id for general options (probed 2026-12-12).** Naming a model the
scenario does not hold unassigned the held model (204), and a `DELETE` on a scenario holding nothing also
answers 204 with `X-Delete-Count: 1`. The same route for capex checks the id (204, `X-Delete-Count: 0`, nothing
unassigned, with `wells` and with `allWells=true`), so this is specific to `general_options`. A report to
ComboCurve was drafted 2026-12-12. `unassign_scenario_general_options_model` takes the model id, as the route
does, sends it stripped and documents the behavior. Because the id is ignored, an unassign naming a deleted
model or a nonexistent id is not probed separately (another type's model id answers 400 `EconTypeMismatch`).

## What would unblock it

ComboCurve's answer to the report. If the route starts checking the id, update the docstring and the
Provenance comment of `unassign_scenario_general_options_model`, and re-run `tests/test_general_options_live.py`.

## Settled 2026-12-14

- The econModelType -> kebab `route` lookup is one function, `APIBase._econ_model_route`
  (`tests/test_econ_model_route_lookup.py`, FluidModel canary included).
- The blank-id rule is one predicate (`closed/write-and-filter-inputs-are-checked-at-some-sites-only.md`).
- `get_scenario_qualifiers_url` checks `econ_name` against `hasQualifiers` in `econModels.json` and sends the
  camelCase form; a type without qualifiers raises `ValueError` (it warned and read every qualifier). Live on dev
  2026-12-14: `econName=generalOptions` and `econName=fluidModel` answered 200 `{}`, while `capex`, `escalation`
  and `depreciation` each answered a list; FluidModel's `hasQualifiers` is false since.
- The 15-read / 16-write discount-row quirk is documented on `post_general_options_models`.

## Files

`src/combocurve_api_helper/general_options.py`, `tests/test_general_options_live.py`.
