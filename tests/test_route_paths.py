"""Correctness check: every `*_url` builder produces the path its operation declares.

Route literals are hand-written, and through 2.1.0 **five** of them were wrong --
`forecast-monthly-volumes`, `forecast-daily-volumes` and `wells-identifiers` were
misspelled in `root.py`, and `type-curves/{id}/fits/{daily,monthly}` were spelled
`{daily,monthly}-fits` in `typecurves.py` (those two routes are v1 and no longer exist in 3.0.0;
three stay pinned here). Every one 404'd with the Google-ESP body
`{"code": 5, "message": "Method does not exist."}`, i.e. the method could never
succeed for any caller. Three were caught by hand; the last two only fell out of
this check.

Nothing else validates a path. `test_docstring_slugs.py` already fetches the same
Postman collection and walks the same item tree, but reads only `item['name']` --
the item also carries `item['request']['url']['path']`, which is what this uses.

Method -> operation is the `https://docs.api.combocurve.com/api/<slug>` link in the
public method's docstring (slug == collection item name, the same mapping
`scripts/generate_docstrings.py` uses). Method -> builder is the repo's naming
convention: `<method>_url`, or for a write verb the `get_`-prefixed builder it shares
with the read method (`delete_company_wells` -> `get_company_wells_url`). A method is
only checked when BOTH resolve, so this is a floor on coverage, not a guarantee of it
-- the `checked` assertion keeps that floor from silently collapsing if a convention
drifts.

Network-dependent, skipped when the collection can't be fetched -- same policy as
`test_docstring_slugs.py` / `test_docstrings_current.py`.
"""

from __future__ import annotations

import inspect
import re
import warnings
from typing import Callable, Optional

from combocurve_api_helper import ComboCurveAPI
from tests.postman_collection import PLACEHOLDER, collection_requests, normalized_segments

_SLUG_RE = re.compile(r'https://docs\.api\.combocurve\.com/api/([a-z0-9-]+)')
# Methods whose route is in the collection but that the naming convention cannot pair with a
# callable builder (no `<verb>` -> `get_` builder of that name, or a by-type builder that asserts on
# the placeholder type). Their paths were checked by hand on 2026-09-30.
_UNCHECKED_BY_DESIGN = (
    'count_econ_model_assignments_by_type_by_id',
    # 2026-11-21: these two gained docs links; like the count, their by-type builder asserts on the
    # placeholder econ-model type, so it cannot be called here.
    'delete_econ_model_assignments_by_type_by_id',
    'get_econ_model_assignments_by_type_by_id',
    'count_econ_run_monthly_exports',
    'get_custom_columns_daily_production',
    'get_custom_columns_monthly_production',
    'get_custom_columns_wells',
    'post_export',
    # 2026-12-09: scenario-level general options compose the by-type assignment routes (no builder of their own).
    'get_scenario_general_options_model',
    'put_scenario_general_options_model',
    'unassign_scenario_general_options_model',
    # 2026-11-12: the v1 compatibility fits wrappers link to the v2 fits/volumes/wells operations, which
    # their native v2 methods (`get_type_curve_volumes`, ..., checked here) send. No path of their own.
    'get_type_curve_daily_fits',
    'get_type_curve_monthly_fits',
    'get_type_curve_representative_fits',
)

# Methods whose builder the naming convention cannot derive, paired by hand so their path is checked.
# `test_published_routes_are_wrapped.py` cannot stand in for this check: its template `:p` matches any
# one segment, so `PATCH .../type-curves/:p` is also reached by `patch_type_curves` sending
# `.../type-curves/batch` (shown by mutation, 2026-11-13).
_BUILDER_BY_METHOD = {
    'delete_scenario_combo': 'get_scenario_combos_url',
    'patch_type_curve': 'get_type_curve_by_id_url',
    'post_type_curve': 'get_type_curves_url',
    'post_type_curve_lookup_table': 'get_type_curve_lookup_tables_url',
    # GET `.../head` sub-routes: the count method reads `X-Query-Count` from a GET, not a HEAD.
    'count_company_formations_with_get': 'get_company_formations_head_url',
    'count_project_formations_with_get': 'get_project_formations_head_url',
    'count_company_shapefiles_with_get': 'get_company_shapefiles_head_url',
    'count_project_shapefiles_with_get': 'get_project_shapefiles_head_url',
}

# Builders whose path legitimately has no collection counterpart.
_EXEMPT = {
    # v2 async export routes live under a different base url and item tree.
    'get_v2_export_url',
    'get_v2_export_by_job_id_url',
}


def _normalize(path_segments: list[str]) -> str:
    """Collapse id segments to `:p` so a built url and a collection template compare equal."""
    return '/' + '/'.join(normalized_segments(path_segments))


def _collection_paths() -> dict[str, str]:
    """slug (collection item name) -> normalized path template."""
    paths: dict[str, str] = {}
    for name, request in collection_requests():
        segments = (request.get('url') or {}).get('path')
        if segments:
            paths[name] = _normalize(segments)
    return paths


def _builder_for(method_name: str, slug: str) -> tuple[str, Callable[..., str]] | tuple[None, None]:
    """Resolve a public method to the `*_url` builder that assembles its path.

    Read methods pair as `<method>_url`. Write verbs and HEAD counts have no builder of
    their own -- they reuse the read builder (`delete_company_wells` / `count_company_wells`
    -> `get_company_wells_url`), so the verb prefix is swapped for `get_` on the second attempt.
    A `-batch` operation (the v2 type-curve writes) has its own `get_<rest>_batch_url`, tried first.
    """
    if method_name in _BUILDER_BY_METHOD:
        builder_name = _BUILDER_BY_METHOD[method_name]
        return builder_name, getattr(ComboCurveAPI, builder_name)

    candidates = [f'{method_name}_url']
    verb, _, rest = method_name.partition('_')
    if verb in {'post', 'put', 'patch', 'delete', 'count'} and rest:
        if slug.endswith('-batch'):
            candidates.insert(0, f'get_{rest}_batch_url')
        candidates.append(f'get_{rest}_url')

    for candidate in candidates:
        builder = getattr(ComboCurveAPI, candidate, None)
        if builder is not None and candidate not in _EXEMPT:
            return candidate, builder

    return None, None


# Arguments a builder checks against a fixed list, so a placeholder would be refused: a qualifier read refuses an
# `econ_name` without qualifiers (`APIBase._qualifier_econ_name`).
_PLACEHOLDER_BY_ARGUMENT = {'econ_name': 'capex'}


def _built_path(builder: Callable[..., str]) -> str:
    """Call `builder` with placeholders for its required args and normalize the result."""
    # Required path arguments, plus an optional `str` path segment whose value is required in
    # practice (`get_project_custom_columns_url`'s `custom_column` defaults to None only so its
    # deprecated keyword alias can stand in for it). `filters` is a dict, so it is never filled.
    required = [
        name
        for name, parameter in list(inspect.signature(builder).parameters.items())[1:]
        if parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
        and (parameter.default is inspect.Parameter.empty or parameter.annotation == Optional[str])
    ]
    # A couple of builders validate an enum argument (`phase`, `series`) and warn when
    # the placeholder is not one of its names. The path is still assembled, and the path
    # is all this checks, so the warning is noise here.
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)
        arguments = [_PLACEHOLDER_BY_ARGUMENT.get(name, PLACEHOLDER) for name in required]
        url = builder(ComboCurveAPI.__new__(ComboCurveAPI), *arguments)

    base = ComboCurveAPI.API_BASE_URL.rsplit('/v1', 1)[0]

    return _normalize(url.split('?')[0][len(base) :].strip('/').split('/'))


def test_url_builders_match_the_collection_route_paths() -> None:
    collection = _collection_paths()

    mismatches: list[str] = []
    unchecked: list[str] = []
    checked = 0

    for name, method in inspect.getmembers(ComboCurveAPI, inspect.isfunction):
        if name.endswith('_url'):
            continue

        slug_match = _SLUG_RE.search(method.__doc__ or '')
        if slug_match is None:
            continue

        builder_name, builder = _builder_for(name, slug_match.group(1))
        expected = collection.get(slug_match.group(1))
        if expected is None:
            continue
        if builder is None:
            unchecked.append(name)
            continue

        try:
            built = _built_path(builder)
        except (TypeError, ValueError, AssertionError):
            # Builder needs an argument shape the placeholder cannot satisfy (the by-type
            # econ-model builders assert on an unknown `econ_model_type`); the slug test
            # still covers its docs link.
            unchecked.append(name)
            continue

        checked += 1
        if built != expected:
            mismatches.append(
                f'{name} (via {builder_name}): builds {built}, collection says {expected} (slug: {slug_match.group(1)})'
            )

    assert not mismatches, 'url builders whose path disagrees with the collection:\n' + '\n'.join(sorted(mismatches))
    # Floor set just under the count at the time of writing (142 builders checked on
    # 2026-09-30, 30 of them count_* methods). 2026-11-05: v1 type-curve methods removed in 3.0.0
    # (133 checked). 2026-11-12: the v2 type-curve links resolve and the embedded lookup tables are
    # added (178 checked). A convention drift that silently stops checking
    # most of the surface should fail loudly rather than pass vacuously.
    assert checked >= 170, f'only {checked} builders were checked -- the slug/builder naming convention drifted'
    # A method whose route IS in the collection but whose builder the convention cannot find or
    # call is unchecked here; each one is named, so a new one fails instead of dropping out silently.
    assert sorted(unchecked) == sorted(_UNCHECKED_BY_DESIGN), f'unchecked routes changed: {sorted(unchecked)}'


def test_the_previously_broken_routes_stay_fixed() -> None:
    """Offline pin for the specific 404s, so a revert fails without needing the network."""
    api = ComboCurveAPI.__new__(ComboCurveAPI)
    base = ComboCurveAPI.API_BASE_URL

    assert api.get_root_forecast_monthly_volumes_url() == f'{base}/forecast-monthly-volumes'
    assert api.get_root_forecast_daily_volumes_url() == f'{base}/forecast-daily-volumes'
    assert api.get_well_identifiers_url() == f'{base}/wells-identifiers'
