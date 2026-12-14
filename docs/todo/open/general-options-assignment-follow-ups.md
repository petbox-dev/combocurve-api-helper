# General-options assignment: follow-ups from the first /code-fix run

Severity: low
Opened: 2026-12-09

## What happens now

`GeneralOptionsAssignments` (`general_options.py`) shipped with these items deferred:

- An unassign that names a deleted model, a nonexistent id or another type's model is unprobed. (The client-side wrong-type guard was removed after a
  2026-12-12 probe: the route answers 400 `EconTypeMismatch` for another type's model id.)
- **The unassign route ignores its model id for general options (probed 2026-12-12).** Naming a model the
  scenario does not hold unassigned the held model (204), and a `DELETE` on a scenario holding nothing
  also answers 204 with `X-Delete-Count: 1`. The same route for capex checks the id (204, `X-Delete-Count: 0`,
  nothing unassigned, with `wells` and with `allWells=true`), so this is specific to `general_options`;
  a report to ComboCurve was drafted 2026-12-12. `unassign_scenario_general_options_model` takes the model id, as
  the route does, sends it (stripped of surrounding whitespace) and documents the behavior. Revisit once ComboCurve answers the report.
- `get_scenario_qualifiers_url` validates `econ_name` against all of `ECON_MODELS`, so
  `econ_name='GeneralOptions'` passes without the "not in list of valid names" warning although general
  options are not in `get_scenario_qualifiers`. What the route answers is unchecked.
- The route-name lookup (`econModelType` to kebab `route`) exists three times: `_econ_model_base.py`
  (`_get_route_for_model`, `_get_route_for_assignment`) and `company_models.py`. Only one copy carries the
  "kebab, not PascalCase" comment.
- The blank-id rule is written at about six sites with different messages and different stripping; the
  new `APIBase._require_nonblank_id` (returns the stripped id) is the seventh form. See
  `write-and-filter-inputs-are-checked-at-some-sites-only.md`.
- The live test hard-codes a server quirk (the read returns 15 discount rows, the write demands 16, dev
  2026-12-09) that no method or doc records; `post_general_options_models` callers copying a model hit it.

## What would unblock it

A decision on the two probe results above. (`tests/test_general_options_live.py` passed on 2026-12-12 before
the rename to `unassign_scenario_general_options_model` and the guard removal; no later run is recorded.)

## Files

`src/combocurve_api_helper/general_options.py`, `_econ_model_base.py`, `company_models.py`, `scenarios.py`,
`tests/test_general_options_live.py`.
