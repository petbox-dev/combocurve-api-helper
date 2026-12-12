# General-options assignment: follow-ups from the first /code-fix run

Severity: low
Opened: 2026-12-09

## What happens now

`GeneralOptionsAssignments` (`general_options.py`) shipped with these items deferred:

- **The wrong-type guard is unproven live.** `_require_general_options_model` refuses an id that is not a
  general-options model of the project, on the reading that the assignment route would take another type's
  id for its own type. No live probe records that. If the route rejects such an id (`EconTypeMismatch`), the
  guard costs one list GET per write for nothing; if it accepts one, the 16 generated per-type assignment
  wrappers have the same unguarded hazard and the check belongs in the generic by-type assignment methods
  (one `get_econ_model_by_id` read of `econModelType`, not a list read).
- Whether a delete for a model the scenario does not hold answers 204 or 404 is unverified (the docstring
  says it changes nothing, not verified live).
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

A dev session: probe a wrong-type id and a non-held delete. (`tests/test_general_options_live.py` passed again
on 2026-12-12 after the review edits.)

## Files

`src/combocurve_api_helper/general_options.py`, `_econ_model_base.py`, `company_models.py`, `scenarios.py`,
`tests/test_general_options_live.py`.
