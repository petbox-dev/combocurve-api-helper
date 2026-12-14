from collections.abc import Iterable, Sequence
from typing import Optional, Union, cast

from requests.structures import CaseInsensitiveDict

from ._assignment_requests import MAX_ASSIGNMENT_WELL_IDS as MAX_ASSIGNMENT_WELL_IDS  # importable public name
from ._assignment_requests import (
    _lookup_table_unassign_filters,
    _qualifier_delete_filters,
    _require_assignment_delete,
    _require_assignment_put,
)
from .base import LIST_SORT_ORDER, WELL_FILTER_LIMIT, APIBase, Item, ItemList, QueryFilters, WriteResponse

GET_LIMIT = 200
GET_LIMIT_MODEL_ASSIGNMENTS = 500  # the documented maximum of `take` on the model and econ-model assignment grids
GET_LIMIT_WELL_INCREMENTALS = 500  # the documented maximum of `take` on the well-incrementals route
MAX_LOOKUP_TABLE_UNASSIGN_WELLS = 500  # the documented maximum body length of the lookup-table unassign route
MAX_LOOKUP_TABLE_ASSIGNMENT_RECORDS = 500  # the documented maximum body length of the lookup-table assignment PUT
# The documented maximum body length of the econ-model assignment PUT and DELETE.
MAX_ECON_MODEL_ASSIGNMENT_RECORDS = 500
# The documented maximum body length of the model-assignment PUT and DELETE.
MAX_MODEL_ASSIGNMENT_RECORDS = 500
# Release 48.1 caps (a longer request is a 400). The two upserts are split into requests of this size: each
# record is written or refused alone, and sending a record again upserts it again.
MAX_SAVED_COMBO_RECORDS = 500  # saved combos per POST / PUT
MAX_QUALIFIER_RECORDS = 340  # qualifiers per POST / PUT
MAX_QUALIFIER_DELETE_NAMES = 20  # `qualifierNames` per qualifier DELETE (documented before 48.1, enforced since)
# Per-request caps stated in ComboCurve's C# SDK docs (read 2026-12-08). Each record is written or refused
# alone, and adding a well to a scenario again changes nothing, so these writes are split into requests.
MAX_SCENARIO_RECORDS = 20  # scenarios per POST / PUT
MAX_SCENARIO_LOOKUP_TABLE_RECORDS = 500  # scenario lookup tables per POST / PUT
MAX_SCENARIO_WELL_IDS = 25_000  # well ids per scenario-wells POST / PUT
MAX_COMBO_DELETE_IDS = 100  # `comboIds` per saved-combo DELETE (refused above, not split)


def _is_value_list(value: object) -> bool:
    """True for a sequence of values other than a `str` (which is one value)."""
    return isinstance(value, Sequence) and not isinstance(value, str)


def _is_unordered_or_one_shot(value: object) -> bool:
    """True for an iterable that is neither a `str` nor a `Sequence`: a set, a generator, a dict view, a numpy
    array. `delete_scenarios` refuses it rather than reading it with `list()`."""
    return isinstance(value, Iterable) and not isinstance(value, (str, bytes, Sequence))


def _well_ids_for_scenario_wells_body(data: Union[Sequence[str], ItemList]) -> ItemList:
    """
    The scenario-wells write body as a list. The route takes id strings; the cast to `ItemList` only satisfies
    the shared write helpers' annotation. Raises `TypeError` for a single string.
    """
    if isinstance(data, str):
        raise TypeError('`data` must be a sequence of well ids, not a single string')
    return cast('ItemList', list(data))


class Scenarios(APIBase):
    ######
    # URLs
    ######

    def get_scenarios_url(self, project_id: str, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for project scenarios scoped from the project's id.
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/scenarios'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_scenario_by_id_url(self, project_id: str, scenario_id: str) -> str:
        """
        Returns the API url for a specific project scenario from its
        scenario id.
        """
        base_url = self.get_scenarios_url(project_id)
        return f'{base_url}/{scenario_id}'

    def get_scenario_combos_url(
        self,
        project_id: str,
        scenario_id: str,
        filters: Optional[QueryFilters] = None,
    ) -> str:
        """
        Returns the API url for the saved combos of a specific scenario. A sequence value in
        `filters` repeats its key (`delete_scenario_combo` `comboIds`).
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        url = f'{base_url}/combos'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    # Provenance: dev tenant 2026-12-14, read-only GETs of one scenario's `/qualifiers?econName=<camelCase>`:
    # `capex` (the control), `escalation` and `depreciation` each answered 200 with a list of one qualifier;
    # `fluidModel` and `generalOptions` answered 200 with `{}`; an unknown name answered 400 `InvalidEconName`.
    # The same read with no `econName` held a key for every type of `econModels.json` but fluidModel and
    # generalOptions, unused types included. So `hasQualifiers` is false for FluidModel and GeneralOptions only.
    # DD&A has no entry in `econModels.json` and was not probed.
    def get_scenario_qualifiers_url(
        self,
        project_id: str,
        scenario_id: str,
        econ_name: Optional[str] = None,
        filters: Optional[QueryFilters] = None,
    ) -> str:
        """
        Returns the API url for qualifiers for a specific project id,
        scenario id, and optionally, econ name. A sequence value in `filters` repeats its key.

        `econ_name` is matched, without case, against every form of `econModels.json` (PascalCase, camelCase or
        kebab: `OwnershipReversion`, `ownershipReversion` and `ownership-reversions`) and sent in its camelCase
        form (`ownershipReversion`). A type without qualifiers (`hasQualifiers` false: GeneralOptions and
        FluidModel, for which the route answered `{}` on the scenario probed) or an unknown name raises
        `ValueError`: left out, the read would return every qualifier. `get_scenario_qualifiers` answers a type
        without qualifiers with `{}` itself.
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        url = f'{base_url}/qualifiers'

        filters = dict(filters or {})

        if econ_name is not None:
            filters['econName'] = self._qualifier_econ_name(econ_name)

        url += self._build_params_string(filters)
        return url

    def get_scenario_wells_url(self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for well assignments for a specific project id and
        scenario id.
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        url = f'{base_url}/well-assignments'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    # Provenance: the `wellId` rules were verified live 2026-11-21.
    def get_scenario_econ_model_assignments_url(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the scenario's econ-model assignment grid
        (per-well assignments across every econ column / qualifier). The route's `wellId` filter takes
        several values as repeated keys (a sequence value): a comma-joined `wellId` is a 400, 100 values
        are accepted and 101 are refused with a 400.
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        url = f'{base_url}/assignments/econ-models'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_scenario_well_incrementals_url(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the incrementals in a scenario: one item per well that has at least one.
        Route: /v1/projects/{projectId}/scenarios/{scenarioId}/well-assignments/incrementals
        """
        base_url = self.get_scenario_wells_url(project_id, scenario_id)
        url = f'{base_url}/incrementals'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_scenario_run_url(self, project_id: str, scenario_id: str) -> str:
        """
        Returns the API url to run a specific scenario.
        Route: /v1/projects/{projectId}/scenarios/{scenarioId}/run
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        return f'{base_url}/run'

    def get_scenario_run_by_job_id_url(self, project_id: str, scenario_id: str, job_id: str) -> str:
        """
        Returns the API url for the status of a specific scenario run job.
        Route: /v1/projects/{projectId}/scenarios/{scenarioId}/run/{jobId}
        """
        base_url = self.get_scenario_run_url(project_id, scenario_id)
        return f'{base_url}/{job_id}'

    def get_scenario_model_assignments_url(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the scenario's model assignments (per-well assignments of
        models to qualifiers, one row per well and incremental index).
        Route: /v1/projects/{projectId}/scenarios/{scenarioId}/assignments/models
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        url = f'{base_url}/assignments/models'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    ###########
    # API calls
    ###########

    # Scenarios

    def get_scenarios(self, project_id: str, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of scenarios scoped from the project's id.

        https://docs.api.combocurve.com/api/get-scenarios
        """
        url = self.get_scenarios_url(project_id, filters)
        params = {'take': GET_LIMIT}
        scenarios = self._get_items(url, params=params)

        return self._keysort(scenarios, LIST_SORT_ORDER)

    def count_scenarios(self, project_id: str, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of scenarios in a project matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-scenarios
        """
        return self._count_items(self.get_scenarios_url(project_id, filters))

    def post_scenarios(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates scenarios for a specific project id. The route takes at most 20 scenarios per request
        (C# SDK docs), so a longer `data` is sent in requests of 20, one envelope per request.

        https://docs.api.combocurve.com/api/post-project-scenarios
        """
        url = self.get_scenarios_url(project_id)
        scenarios = cast('list[WriteResponse]', self._post_items(url, data, chunksize=MAX_SCENARIO_RECORDS))

        return scenarios

    def put_scenarios(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts scenarios for a specific project id. Sent in requests of at most 20 scenarios (C# SDK
        docs), one envelope per request. Since ComboCurve 48.1 a rename changes only the scenario's
        name, within the project: it no longer drops the scenario's wells or takes over a scenario of
        another project.

        https://docs.api.combocurve.com/api/put-project-scenarios
        """
        url = self.get_scenarios_url(project_id)
        scenarios = cast('list[WriteResponse]', self._put_items(url, data, chunksize=MAX_SCENARIO_RECORDS))

        return scenarios

    def delete_scenarios(
        self,
        project_id: str,
        scenario_name: Union[str, Sequence[str], None] = None,
        scenario_id: Union[str, Sequence[str], None] = None,
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes scenarios for a specific project id.

        `scenario_name` and `scenario_id` each take one value (a `str`) or a sequence of at most 100; at least one
        of the two is required. A sequence is sent as one repeated `name` or `id` key per value, as ComboCurve's C#
        SDK documents the lists (at most 100 each); documented by ComboCurve's C# SDK; not verified live (this
        method deletes, so it was not run). More than 100 values, an empty sequence, a blank value, or an iterable
        that is neither a `str` nor a `Sequence` (a set, a generator, a numpy array) is refused with `ValueError`
        before any request. A `str` is one value, never split on commas: a scenario name may hold one.
        Names are sent as given; ids are stripped.

        https://docs.api.combocurve.com/api/delete-project-scenarios

        Returns the headers from the delete response where 'X-Delete-Count' is
        the number of wells deleted.
        """
        for argument, value in (('scenario_name', scenario_name), ('scenario_id', scenario_id)):
            if _is_unordered_or_one_shot(value):
                # A set has no order and a generator is read once; `list()` of either is not the caller's list.
                raise ValueError(
                    f'{argument} must be a str or a sequence (a list or tuple), not {type(value).__name__}'
                )
        filters: dict[str, Union[str, Sequence[str]]] = {}
        if _is_value_list(scenario_name) or _is_value_list(scenario_id):
            if scenario_name is not None:
                filters['name'] = self._scenario_delete_values(scenario_name, 'scenario_name', is_name=True)
            if scenario_id is not None:
                filters['id'] = self._scenario_delete_values(scenario_id, 'scenario_id', is_name=False)
        else:
            # One value each (a `str`, or an untyped caller's `int` id): the shared single-value check.
            filters.update(
                self._require_any_filter(
                    {'name': ('scenario_name', scenario_name), 'id': ('scenario_id', scenario_id)},
                    'scenario_name or scenario_id',
                    names={'name'},
                )
            )

        url = self.get_scenarios_url(project_id, filters)
        return self._delete_headers(url)

    @staticmethod
    def _scenario_delete_values(values: Union[str, Sequence[str]], argument: str, *, is_name: bool) -> list[str]:
        """The values of one `delete_scenarios` filter as a list: a `str` is one value; a sequence holds at most
        `WELL_FILTER_LIMIT` (100) values, none blank. Names are kept as given, ids stripped."""
        listed = [values] if isinstance(values, str) else list(values)
        if not listed:
            raise ValueError(f'{argument} must name at least one scenario; it is an empty sequence')
        APIBase._require_at_most(len(listed), WELL_FILTER_LIMIT, argument, 'values')
        if is_name:
            return [APIBase._require_nonblank_name(value, argument) for value in listed]
        return [APIBase._require_nonblank_id(value, argument) for value in listed]

    def get_scenario_by_id(self, project_id: str, scenario_id: str) -> Item:
        """
        Returns a specific scenario from its scenario id.

        https://docs.api.combocurve.com/api/get-scenario-by-id

        Example response:
        {
            "createdAt": "2020-01-01",
            "id": "5e272d38b78910dd2a1bd691",
            "name": "Example",
            "updatedAt": "2020-01-01"
        }
        """
        url = self.get_scenario_by_id_url(project_id, scenario_id)
        scenarios = self._get_items(url)

        return scenarios[0]

    # Combos

    def get_scenario_combos(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the saved combos (combo groups) of a specific scenario. Each one carries
        `id`, `savedName`, `updatedAt` and its `combos`.

        `filters` take `savedName`, `updatedAt` (with the `[lt]`, `[le]`, `[gt]` and `[ge]`
        operators) and `sort` (a field name, `-` before it for descending, e.g. `-updatedAt`).
        The saved combos are returned in the order received, so `sort` decides the order.

        https://docs.api.combocurve.com/api/get-scenario-combos-read
        """
        url = self.get_scenario_combos_url(project_id, scenario_id, filters)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)

    def count_scenario_combos(self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of combos in a scenario matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-scenario-combos-count
        """
        return self._count_items(self.get_scenario_combos_url(project_id, scenario_id, filters))

    # Provenance: rules the API docs do not state (2026-11-21).
    def post_scenario_combos(self, project_id: str, scenario_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates scenario combos for a specific project id and scenario id.

        Each entry of `data` is one saved combo: `savedName` and its `combos` (`comboName`, `selected`,
        `qualifiers` of `assumption` + `qualifierName`). At least one combo must have `selected: true`
        (`RequiredSelectedCombo`), and two combos that resolve to the same qualifiers are a duplicate
        (`ValidationError: Duplicate combo`) even under different names. A refused saved combo comes back
        as a per-record error in the 207 envelope, not as an exception, and nothing of it is written. The
        route takes at most 500 saved combos per request (ComboCurve 48.1), so a longer `data` is sent in
        requests of 500, one envelope per request.

        https://docs.api.combocurve.com/api/post-scenario-combos-upsert

        Example data:
        [
            {
                "savedName": "string",
                "combos": [
                    {
                        "comboName": "string",
                        "qualifiers": [
                            {
                                "assumption": "string",
                                "qualifierName": "string"
                            }
                        ],
                        "selected": true,
                        "facilityNetworkName": "string"
                    }
                ]
            }
        ]

        Example response:
        {
            "failedCount": 123,
            "generalErrors": [
                {
                    "chosenID": "string",
                    "location": "string",
                    "message": "string",
                    "name": "Example"
                }
            ],
            "results": [
                {
                    "chosenID": "string",
                    "code": 123,
                    "status": "string"
                }
            ],
            "successCount": 123
        }
        """
        url = self.get_scenario_combos_url(project_id, scenario_id)
        scenarios = cast('list[WriteResponse]', self._post_items(url, data, chunksize=MAX_SAVED_COMBO_RECORDS))

        return scenarios

    def put_scenario_combos(self, project_id: str, scenario_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts scenario combos for a specific project id and scenario id, by `savedName`. The body and its
        rules are those of `post_scenario_combos` (one `selected: true` combo per saved combo; no two combos
        resolving to the same qualifiers); a refused saved combo is a per-record error in the 207 envelope.
        Sent in requests of at most 500 saved combos (ComboCurve 48.1), one envelope per request.

        https://docs.api.combocurve.com/api/put-scenario-combos-upsert

        Example data:
        [
            {
                "savedName": "string",
                "combos": [
                    {
                        "comboName": "string",
                        "qualifiers": [
                            {
                                "assumption": "string",
                                "qualifierName": "string"
                            }
                        ],
                        "selected": true,
                        "facilityNetworkName": "string"
                    }
                ]
            }
        ]

        Example response:
        {
            "failedCount": 123,
            "generalErrors": [
                {
                    "chosenID": "string",
                    "location": "string",
                    "message": "string",
                    "name": "Example"
                }
            ],
            "results": [
                {
                    "chosenID": "string",
                    "code": 123,
                    "status": "string"
                }
            ],
            "successCount": 123
        }
        """
        url = self.get_scenario_combos_url(project_id, scenario_id)
        scenarios = cast('list[WriteResponse]', self._put_items(url, data, chunksize=MAX_SAVED_COMBO_RECORDS))

        return scenarios

    # Provenance: the `comboIds` behavior was verified live 2026-11-12.
    def delete_scenario_combo(
        self,
        project_id: str,
        scenario_id: str,
        saved_name: str,
        combo_ids: Optional[Sequence[str]] = None,
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes a saved combo (combo group) of a specific scenario, or, with `combo_ids`, only
        those combos from it. A saved combo cannot lose all its combos this way: to remove all of
        them, delete the saved combo or replace its combos with `put_scenario_combos`.

        `combo_ids` are the `id` values of the combos in `get_scenario_combos`, sent as a repeated
        `comboIds` key (`?comboIds=a&comboIds=b`). A comma-joined value
        answers 400 (`... is not a valid ObjectId`), an id of another saved combo answers 400, and
        `comboName` (in the "Scenario Combos Overview" docs page) answers 400 `Unrecognized field`.
        More than 100 `combo_ids` are refused before sending (the route's cap, C# SDK docs).

        https://docs.api.combocurve.com/api/delete-scenario-combos-delete

        Returns the headers from the delete response, where 'X-Delete-Count' is the number of
        saved combos deleted (or, with `combo_ids`, the number of combos deleted).
        """
        filters: dict[str, Union[str, Sequence[str]]] = {
            'savedName': self._require_nonblank_name(saved_name, 'saved_name')
        }
        if combo_ids is not None:
            # An empty `comboIds` is dropped from the query, and the call would then delete the
            # whole saved combo. `combo_ids=None` is the way to ask for that.
            combo_id_list = self._require_id_sequence(combo_ids, 'combo_ids')
            self._require_at_most(len(combo_id_list), MAX_COMBO_DELETE_IDS, 'combo_ids', 'ids')
            filters['comboIds'] = combo_id_list

        url = self.get_scenario_combos_url(project_id, scenario_id, filters)
        return self._delete_headers(url)

    # Qualifiers

    def get_scenario_qualifiers(self, project_id: str, scenario_id: str, econ_name: Optional[str] = None) -> Item:
        """
        Returns a list of qualifiers for a specific project id, scenario id and
        econ name.

        `econ_name` may be in any form (`get_scenario_qualifiers_url`). A known type without qualifiers
        (`hasQualifiers` false: GeneralOptions, FluidModel) returns `{}` without a request: the route answered
        `{}` for both on the scenario probed (Provenance on `get_scenario_qualifiers_url`). An unknown name
        raises `ValueError`.

        https://docs.api.combocurve.com/api/get-qualifiers-read
        """
        if econ_name is not None:
            model = self._econ_model_entry_in_any_form(econ_name)
            if model is not None and not model['hasQualifiers']:
                return {}
        url = self.get_scenario_qualifiers_url(project_id, scenario_id, econ_name)
        qualifiers = self._get_items(url)

        return qualifiers[0]

    # Provenance: the per-record 400 for a longer name was verified live 2026-12-08.
    def post_scenario_qualifiers(self, project_id: str, scenario_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates scenario qualifiers for a specific project id and scenario id. Each record is
        `{"econModel": <camelCase econ name>, "name": ...}`.

        A qualifier name is at most 16 characters (ComboCurve 48.1 applies the UI's naming rules; a
        longer one is a per-record 400 `ValueError` in the 207 envelope): check `failedCount`. The route
        takes at most 340 records per request, so a longer `data` is sent in requests of 340, one envelope
        per request.

        https://docs.api.combocurve.com/api/post-qualifiers-upsert
        """
        url = self.get_scenario_qualifiers_url(project_id, scenario_id)
        scenarios = cast('list[WriteResponse]', self._post_items(url, data, chunksize=MAX_QUALIFIER_RECORDS))

        return scenarios

    def put_scenario_qualifiers(self, project_id: str, scenario_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts scenario qualifiers for a specific project id and scenario id. Same 16-character
        name rule and 340-record requests as `post_scenario_qualifiers`; since 48.1 the route still
        answers 207 when one record is invalid.

        https://docs.api.combocurve.com/api/put-qualifiers-upsert
        """
        url = self.get_scenario_qualifiers_url(project_id, scenario_id)
        scenarios = cast('list[WriteResponse]', self._put_items(url, data, chunksize=MAX_QUALIFIER_RECORDS))

        return scenarios

    # Provenance: the comma-joined behavior was verified live 2026-12-08; the repeated form deleted both.
    def delete_scenario_qualifiers(
        self,
        project_id: str,
        scenario_id: str,
        econ_names: Union[str, Sequence[str]],
        qualifier_names: Union[str, Sequence[str]],
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes scenario qualifiers for a specific project id and scenario id: each name of
        `qualifier_names` in each column of `econ_names` (camelCase econ names).

        Each argument is a sequence of names, or one name, or names joined with `,` (split here).
        They go as one repeated query key per name (`qualifierNames=A&qualifierNames=B`). Until 3.3.x
        a comma-joined string was sent as one value, which the route reads as ONE name: with two or
        more names it answered 204 with `X-Delete-Count: 0` and deleted nothing. More than 20 names in
        either argument are refused before sending: the route answers 400 above 20 since ComboCurve 48.1.

        https://docs.api.combocurve.com/api/delete-qualifiers-delete

        Returns the headers from the delete response where 'X-Delete-Count' is
        the number of qualifiers deleted.
        """
        filters = _qualifier_delete_filters(econ_names, qualifier_names, MAX_QUALIFIER_DELETE_NAMES)
        url = self.get_scenario_qualifiers_url(project_id, scenario_id, filters=filters)
        return self._delete_headers(url)

    # Scenario Wells

    def get_scenario_wells(self, project_id: str, scenario_id: str) -> ItemList:
        """
        Returns a list of well assignments for a specific project id and
        scenario id.

        https://docs.api.combocurve.com/api/get-scenario-wells-read
        """
        url = self.get_scenario_wells_url(project_id, scenario_id)
        return self._get_items(url)

    # Provenance: the `take` and `skip` behavior was verified live 2026-12-08.
    def get_scenario_econ_model_assignments(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the scenario's econ-model assignment grid: one entry per well,
        each listing its assumption columns and, per column, the
        qualifierName -> assigned econModelId mapping.

        Distinct from `get_scenario_wells` (well *membership*, the
        `/well-assignments` route) and from
        `get_econ_model_assignments_by_type_by_id` (assignments *of one* econ
        model, the `/econ-models/{type}/{id}/assignments` route). This is the
        scenario-wide grid at `/scenarios/{id}/assignments/econ-models`.

        `filters` take `model`, `qualifierName`, `wellId` and `incrementalIndex` (C# SDK docs). `wellId`
        may be a list, sent as repeated keys; a longer list than 100 is split into requests of 100 wells
        and the rows are combined in request order. Pages of 500 (the route's maximum `take`; its default
        is 25) are followed to the end through the `Link` header. `take`
        and `skip` are honored (before 3.4.0 this docstring said they were ignored and the method read
        pages of 25), and `take=501` is a 400.
        """
        return self._get_items_in_value_batches(
            lambda batch_filters: self.get_scenario_econ_model_assignments_url(project_id, scenario_id, batch_filters),
            filters,
            'wellId',
            {'take': GET_LIMIT_MODEL_ASSIGNMENTS},
        )

    def get_scenario_well_incrementals(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the incrementals in a scenario: one item per well that has at least one, with the
        incremental indexes it has. Wells without incrementals are left out. `filters` take `wellId`,
        `incrementalIndex`, `take`, `skip` and `cursor`.

        `wellId` may be a list of well ids, sent as repeated `wellId` keys. The API accepts at most
        100 per request, so a longer list is de-duplicated and split into requests of 100 wells, and
        the items are combined in request order (not re-sorted). Pages of 500 wells (the route's
        maximum `take`) are requested; a `take` in `filters` replaces that page size.

        Use an index as `incrementalIndex` on `get_scenario_econ_model_assignments` /
        `put_scenario_econ_model_assignments` records to target that incremental; without it those
        routes target each well's base row. Only incremental 1 is evaluated by ComboCurve.

        https://docs.api.combocurve.com/api/get-scenario-well-incrementals

        Example response:
        [
            {
                "wellId": "5e272d38b78910dd2a1bd691",
                "incrementalIndexes": [
                    123
                ],
                "ambiguousIncrementalIndexes": [
                    123
                ]
            }
        ]
        """
        return self._get_items_in_value_batches(
            lambda batch_filters: self.get_scenario_well_incrementals_url(project_id, scenario_id, batch_filters),
            filters,
            'wellId',
            {'take': GET_LIMIT_WELL_INCREMENTALS},
        )

    def put_scenario_econ_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Assigns econ models to wells in a scenario. Each entry of `data` has `econModelId`, `model`
        (the econ column), `qualifierName`, and `wellIds` or `allWells`; `incrementalIndex` targets an
        incremental instead of the base row. Each record returns its own result; wells a record could
        not write are listed in its `errors` and the rest are written. A facility or a proposed well in
        `wellIds` is not written (`NonWellEntityNotAssignable`).

        The route takes at most 500 records and 25,000 `wellIds` (summed across the records) per
        request, and 325,000 scenario-well-assignments in total. This method sends one request and
        raises `ValueError` before sending for an empty `data`, more than 500 records, or more than
        25,000 `wellIds`. It does not split the request (a split write can leave its earlier requests
        applied when a later one fails): split `data` yourself to send more. The one request is not all or
        nothing: its 207 answers each record on its own.
        The 325,000 total is not checked here (an `allWells` record counts every row it resolves to).

        https://docs.api.combocurve.com/api/put-scenario-econ-model-assignments

        Example data:
        [
            {
                "econModelId": "5e272d38b78910dd2a1bd691",
                "model": "pricing",
                "qualifierName": "string",
                "incrementalIndex": 123,
                "wellIds": [
                    "string"
                ],
                "allWells": true
            }
        ]

        Example response:
        {
            "generalErrors": [
                {
                    "name": "Example",
                    "message": "string",
                    "location": "string"
                }
            ],
            "results": [
                {
                    "status": "string",
                    "code": 123,
                    "wellsUpdated": 123,
                    "wellsFailed": 123,
                    "errors": [
                        {
                            "name": "Example",
                            "message": "string",
                            "location": "string"
                        }
                    ]
                }
            ],
            "failedCount": 123,
            "successCount": 123
        }
        """
        _require_assignment_put(data, MAX_ECON_MODEL_ASSIGNMENT_RECORDS)
        url = self.get_scenario_econ_model_assignments_url(project_id, scenario_id)
        return cast('list[WriteResponse]', self._put_items(url, data))

    # Provenance: records with no `allWells` and no `wellIds`, with `allWells: false` and no wells, with `wellIds: []`,
    # and with both answered 400 (`InvalidWellTarget` "Provide exactly one of `wellIds` or `allWells`", or `TypeError`
    # at `[0].allWells` / `[0].wellIds`) and left every assignment in place; a valid `wellIds` record cleared one well
    # (204, `X-Delete-Count: 1`). Probed 2026-12-10 on a throwaway scenario.
    def delete_scenario_econ_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> CaseInsensitiveDict[str]:
        """
        Clears econ-model assignments in a scenario. Each entry of `data` has `model`, `qualifierName`,
        `wellIds` or `allWells`, and optionally `econModelId` (then only slots holding that econ model are
        cleared) and `incrementalIndex`. The delete is all-or-nothing: if any record or well is invalid,
        nothing is cleared.

        Refused with `ValueError` before anything is sent:

        - an empty `data`, or more than 500 records (the route's documented maximum). The method sends
          one request and does not split a longer `data`, because a second request could leave the first
          one applied, which the all-or-nothing rule forbids;
        - a record without `allWells: true` whose `wellIds` is absent, empty, a bare `str`, or holds an
          empty id (an unresolved lookup), as `delete_scenario_model_assignments` refuses. The server answers
          400 and removes nothing for a single record with no wells (absent or empty `wellIds`); the bare
          `str`, the empty id and a mixed batch were not sent to it;
        - a record without a `model` that is a non-blank string, and a record whose `qualifierName` key
          is blank or null (leave the key out to name no qualifier): a blank selector the route may read
          as no selector would widen the delete.

        https://docs.api.combocurve.com/api/delete-scenario-econ-model-assignments

        Returns the headers from the delete response.

        Example data:
        [
            {
                "model": "risking",
                "qualifierName": "string",
                "incrementalIndex": 123,
                "wellIds": [
                    "string"
                ],
                "allWells": true,
                "econModelId": "5e272d38b78910dd2a1bd691"
            }
        ]
        """
        _require_assignment_delete(data, MAX_ECON_MODEL_ASSIGNMENT_RECORDS)
        url = self.get_scenario_econ_model_assignments_url(project_id, scenario_id)
        return self._delete_headers(url, data)

    def post_scenario_wells(
        self, project_id: str, scenario_id: str, data: Union[Sequence[str], ItemList]
    ) -> list[WriteResponse]:
        """
        Creates scenario well assignments for a specific project id and scenario id.

        `data` is a sequence of well ids: the route body is a JSON array of id strings, not of objects.
        `ItemList` is still accepted so that callers that cast their ids to it keep type-checking. A
        single string raises `TypeError` before anything is sent; it would be sent as one id per character.
        The route takes at most 25,000 ids per request (C# SDK docs), so a longer list is sent in
        requests of 25,000, one envelope per request.

        https://docs.api.combocurve.com/api/post-scenario-wells-upsert
        """
        well_ids = _well_ids_for_scenario_wells_body(data)
        url = self.get_scenario_wells_url(project_id, scenario_id)
        scenarios = cast('list[WriteResponse]', self._post_items(url, well_ids, chunksize=MAX_SCENARIO_WELL_IDS))

        return scenarios

    def put_scenario_wells(
        self, project_id: str, scenario_id: str, data: Union[Sequence[str], ItemList]
    ) -> list[WriteResponse]:
        """
        Upserts scenario well assignments for a specific project id and scenario id.

        `data` is a sequence of well ids: the route body is a JSON array of id strings, not of objects.
        `ItemList` is still accepted so that callers that cast their ids to it keep type-checking. A
        single string raises `TypeError` before anything is sent; it would be sent as one id per character.
        Sent in requests of at most 25,000 ids (C# SDK docs), one envelope per request.

        https://docs.api.combocurve.com/api/put-scenario-wells-upsert
        """
        well_ids = _well_ids_for_scenario_wells_body(data)
        url = self.get_scenario_wells_url(project_id, scenario_id)
        scenarios = cast('list[WriteResponse]', self._put_items(url, well_ids, chunksize=MAX_SCENARIO_WELL_IDS))

        return scenarios

    # Provenance: the comma-joined 400 and the repeated-key 204 were verified live 2026-11-21. The 400 for 101 ids and
    # the 431 for 500 were verified live 2026-11-21.
    def delete_scenario_wells(
        self, project_id: str, scenario_id: str, wells: Union[str, Sequence[str]]
    ) -> CaseInsensitiveDict[str]:
        """
        Removes wells from a scenario. `wells` is a sequence of well ids, or a string of one id or
        several joined with `,` (kept for backward compatibility). Both are sent as one repeated
        `wells` key per id (`wells=a&wells=b`): the route answers a comma-joined value of two ids
        with 400 `RequestStructureError` (`` `a,b` is not a valid ObjectId ``) and removes nothing,
        and removes both wells with the repeated keys (204). Before this, the method sent the string as
        given, so a comma-joined list could not succeed.

        Refused with `ValueError` before anything is sent: an empty `wells` (string or sequence), a
        string with an empty element between commas (`','`, `'a,'`, `'a,,b'`), or a sequence holding
        an empty id. Each would send a blank well id. The whitespace around each id is stripped.

        At most 100 well ids per call: the route answers 101 with 400 `RequestStructureError`
        (`` `[object Object]` is not a valid ObjectId ``) and 500 with 431.
        A longer `wells` raises `ValueError` before anything is sent; it is not split, so a call
        never leaves part of the list removed. Call once per 100 ids.

        https://docs.api.combocurve.com/api/delete-scenario-wells-delete

        Returns the headers from the delete response where 'X-Delete-Count' is
        the number of wells deleted.
        """
        well_ids = self._split_ids(wells, 'wells')
        self._require_at_most(len(well_ids), WELL_FILTER_LIMIT, 'wells', 'well ids')

        url = self.get_scenario_wells_url(project_id, scenario_id, {'wells': well_ids})
        return self._delete_headers(url)

    # Scenario run

    def post_scenario_run(self, project_id: str, scenario_id: str, data: Optional[Item] = None) -> Item:
        """
        Starts an (async) run of a specific scenario. All fields of `data` are optional
        (`wellIds`, `incrementalIndex`, `econSettingId`, `econReportSettingId`, `comboSettingId`,
        `runModels`, `runMode`, `suggestedHeaders`, `prodAnalyticsType`, `timeZone`). The route does
        not accept `scenarioWellAssignmentIds`.

        ComboCurve answers 202 with the job id. Poll `get_scenario_run_by_job_id` for the status.

        ComboCurve's C# SDK documents two refusals; not verified live (verifying needs a run). 409: the scenario
        already has an economics run in progress; it is raised as `requests.HTTPError`, and the run is not
        queued. 429: the tenant has too many economics runs in progress through the external API; the
        transport retries a 429 for every method, a POST included (up to 5 retries, each after `Retry-After`
        capped at 120 seconds, within the 600-second budget of one call), and raises `requests.HTTPError`
        when the 429 persists.

        https://docs.api.combocurve.com/api/post-scenario-run

        Example data:
        {
            "wellIds": [
                "string"
            ],
            "incrementalIndex": 123,
            "econSettingId": "5e272d38b78910dd2a1bd691",
            "econReportSettingId": "5e272d38b78910dd2a1bd691",
            "comboSettingId": "5e272d38b78910dd2a1bd691",
            "runModels": "economics_only",
            "runMode": "fast",
            "suggestedHeaders": true,
            "prodAnalyticsType": "calendar",
            "timeZone": "string",
            "calculationDurationYears": 123,
            "dailyDurationYears": 123
        }

        Example response:
        {
            "jobId": "5e272d38b78910dd2a1bd691"
        }
        """
        # The run endpoint receives a single object body, not a list, so `self._post_items`
        # (which chunks a list) does not apply.
        url = self.get_scenario_run_url(project_id, scenario_id)
        return self._send_for_item('post', url, {} if data is None else data)

    def get_scenario_run_by_job_id(self, project_id: str, scenario_id: str, job_id: str) -> Item:
        """
        Returns the status of a specific scenario run job from its job id.

        https://docs.api.combocurve.com/api/get-scenario-run-status

        Example response:
        {
            "jobId": "5e272d38b78910dd2a1bd691",
            "status": "pending",
            "progress": 123,
            "createdAt": "2020-01-01T00:00:00.000Z",
            "startedAt": "2020-01-01T00:00:00.000Z",
            "completedAt": "2020-01-01T00:00:00.000Z",
            "result": {
                "runModels": "economics_only",
                "project": "string",
                "scenario": "string",
                "econRunId": "5e272d38b78910dd2a1bd691"
            },
            "error": "string"
        }
        """
        url = self.get_scenario_run_by_job_id_url(project_id, scenario_id, job_id)
        jobs = self._get_items(url)

        return jobs[0]

    # Scenario model assignments

    # Provenance: a row without `incrementalIndex` was seen live 2026-11-05; Postman shows it.
    def get_scenario_model_assignments(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the scenario's model assignments: one row per well and incremental index, each
        listing its models and, per model, the qualifier name -> model id assignments.

        `filters` take `model`, `qualifierName`, `wellId`, `incrementalIndex`. `wellId` may be a list
        of well ids, sent as repeated `wellId` keys. The API accepts at most 100 per request, so a
        longer list is split into requests of 100 wells and the rows are combined in request order
        (the rows are not re-sorted). The rows are returned in the order received. `incrementalIndex`
        can be absent from a row, although the example below shows it.

        https://docs.api.combocurve.com/api/get-scenario-model-assignments

        Example response:
        [
            {
                "wellId": "5e272d38b78910dd2a1bd691",
                "incrementalIndex": 123,
                "models": [
                    {
                        "model": "forecast",
                        "assignments": [
                            {
                                "qualifierName": "string",
                                "modelId": "5e272d38b78910dd2a1bd691",
                                "series": "P50"
                            }
                        ]
                    }
                ]
            }
        ]
        """
        return self._get_items_in_value_batches(
            lambda batch_filters: self.get_scenario_model_assignments_url(project_id, scenario_id, batch_filters),
            filters,
            'wellId',
            {'take': GET_LIMIT_MODEL_ASSIGNMENTS},
        )

    def put_scenario_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList, add_wells_to_forecast: bool = False
    ) -> list[WriteResponse]:
        """
        Upserts scenario model assignments. Each entry of `data` has `model`, `qualifierName`,
        `incrementalIndex`, `wellIds` or `allWells`, `modelId` and `series`. Each record returns its
        own result; wells a record could not write are listed in its `errors` and the rest are written.

        The route takes at most 500 records and 25,000 `wellIds` (summed across the records) per
        request, and 325,000 scenario-well-assignments in total. This method sends one request and
        raises `ValueError` before sending for an empty `data`, more than 500 records, or more than
        25,000 `wellIds`. It does not split the request (a split write can leave its earlier requests
        applied when a later one fails): split `data` yourself to send more. The one request is not all or
        nothing: its 207 answers each record on its own.
        The 325,000 total is not checked here (an `allWells` record counts every row it resolves to).

        **With `add_wells_to_forecast=True` this also changes the forecast: ComboCurve adds the
        targeted wells to it.**

        https://docs.api.combocurve.com/api/put-scenario-model-assignments

        Example data:
        [
            {
                "model": "forecast",
                "qualifierName": "string",
                "incrementalIndex": 123,
                "wellIds": [
                    "string"
                ],
                "allWells": true,
                "modelId": "5e272d38b78910dd2a1bd691",
                "series": "P50"
            }
        ]

        Example response:
        {
            "generalErrors": [
                {
                    "name": "Example",
                    "message": "string",
                    "location": "string"
                }
            ],
            "results": [
                {
                    "status": "string",
                    "code": 123,
                    "wellsUpdated": 123,
                    "wellsFailed": 123,
                    "wellsAddedToForecast": 123,
                    "errors": [
                        {
                            "name": "Example",
                            "message": "string",
                            "location": "string"
                        }
                    ]
                }
            ],
            "failedCount": 123,
            "successCount": 123
        }
        """
        _require_assignment_put(data, MAX_MODEL_ASSIGNMENT_RECORDS)
        filters: Optional[dict[str, str]] = {'addWellsToForecast': 'true'} if add_wells_to_forecast else None
        url = self.get_scenario_model_assignments_url(project_id, scenario_id, filters)
        assignments = cast('list[WriteResponse]', self._put_items(url, data))

        return assignments

    # Provenance: records with no `allWells` and no `wellIds`, with `allWells: false` and no wells, with `wellIds: []`,
    # and with both answered 400 and left every slot in place; a valid `wellIds` record cleared one well (204,
    # `X-Delete-Count: 1`). Probed 2026-12-10 on a throwaway scenario with a throwaway forecast.
    def delete_scenario_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes scenario model assignments. Each entry of `data` has `model`, `qualifierName`,
        `incrementalIndex`, `wellIds` or `allWells`, and `modelId` (then only slots holding that
        forecast are cleared). The delete is all-or-nothing on the server: if any record or well is
        invalid, nothing is cleared.

        Refused with `ValueError` before anything is sent:

        - an empty `data`, or more than 500 records (the route's documented maximum). The method
          sends one request and does not split a longer `data`, because a second request could leave
          the first one applied, which the all-or-nothing rule forbids;
        - a record without `allWells: true` whose `wellIds` is absent, empty, a bare `str`, or holds
          an empty id (an unresolved lookup). The server answers 400 and clears nothing for a single
          record with no wells (absent or empty `wellIds`); the bare `str`, the empty id and a mixed
          batch were not sent to it;
        - a record without a `model` that is a non-blank string, and a record whose `qualifierName` key
          is blank or null (leave the key out to name no qualifier): a blank selector the route may read
          as no selector would widen the delete.

        https://docs.api.combocurve.com/api/delete-scenario-model-assignments

        Returns the headers from the delete response.

        Example data:
        [
            {
                "model": "pSeries",
                "qualifierName": "string",
                "incrementalIndex": 123,
                "wellIds": [
                    "string"
                ],
                "allWells": true,
                "modelId": "5e272d38b78910dd2a1bd691"
            }
        ]
        """
        _require_assignment_delete(data, MAX_MODEL_ASSIGNMENT_RECORDS)
        url = self.get_scenario_model_assignments_url(project_id, scenario_id)
        return self._delete_headers(url, data)

    # Scenario lookup-tables (project-scoped: /scenarios/lookup-tables)

    def get_scenario_lookup_tables_url(self, project_id: str, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url of scenario lookup-tables for a specific project id.
        Route: /v1/projects/{projectId}/scenarios/lookup-tables
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/scenarios/lookup-tables'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_scenario_lookup_table_by_id_url(
        self, project_id: str, lookup_table_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url for a specific scenario lookup-table from its id.
        """
        base_url = self.get_scenario_lookup_tables_url(project_id)
        url = f'{base_url}/{lookup_table_id}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_scenario_lookup_tables(self, project_id: str, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of scenario lookup-tables for a specific project id.
        """
        url = self.get_scenario_lookup_tables_url(project_id, filters)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)

    def count_scenario_lookup_tables(self, project_id: str, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of scenario lookup tables matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-scenario-lookup-tables
        """
        return self._count_items(self.get_scenario_lookup_tables_url(project_id, filters))

    def get_scenario_lookup_table_by_id(self, project_id: str, lookup_table_id: str) -> Item:
        """
        Returns a specific scenario lookup-table from its id.
        """
        url = self.get_scenario_lookup_table_by_id_url(project_id, lookup_table_id)
        lookup_tables = self._get_items(url)
        return lookup_tables[0]

    def post_scenario_lookup_tables(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates scenario lookup-tables for a specific project id. Sent in requests of at most 500
        tables (C# SDK docs), one envelope per request.
        """
        url = self.get_scenario_lookup_tables_url(project_id)
        return cast('list[WriteResponse]', self._post_items(url, data, chunksize=MAX_SCENARIO_LOOKUP_TABLE_RECORDS))

    def put_scenario_lookup_tables(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts scenario lookup-tables for a specific project id. Sent in requests of at most 500
        tables (C# SDK docs), one envelope per request.
        """
        url = self.get_scenario_lookup_tables_url(project_id)
        return cast('list[WriteResponse]', self._put_items(url, data, chunksize=MAX_SCENARIO_LOOKUP_TABLE_RECORDS))

    def delete_scenario_lookup_table_by_id(self, project_id: str, lookup_table_id: str) -> CaseInsensitiveDict[str]:
        """
        Deletes a specific scenario lookup-table from its id.

        https://docs.api.combocurve.com/api/delete-scenario-lookup-table-by-id

        Returns the headers from the delete response.
        """
        url = self.get_scenario_lookup_table_by_id_url(project_id, lookup_table_id)
        return self._delete_headers(url)

    # Scenario lookup-table assignments (/scenarios/{id}/assignments/lookup-tables)

    def get_scenario_lookup_table_assignments_url(
        self, project_id: str, scenario_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url for a scenario's lookup-table assignments.
        Route: /v1/projects/{projectId}/scenarios/{scenarioId}/assignments/lookup-tables
        """
        base_url = self.get_scenario_by_id_url(project_id, scenario_id)
        url = f'{base_url}/assignments/lookup-tables'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_scenario_lookup_table_assignment_by_id_url(
        self, project_id: str, scenario_id: str, lookup_table_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url for a specific scenario lookup-table assignment from its id.
        """
        base_url = self.get_scenario_lookup_table_assignments_url(project_id, scenario_id)
        url = f'{base_url}/{lookup_table_id}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    # Provenance: the `column` and `qualifierName` rules were verified live 2026-11-13. The active-qualifier read was
    # verified live 2026-11-13 (forecast column): with the table assigned in three qualifiers, it returned `Default`
    # while `Default` was active and `Seller` after `Seller` was made active.
    def get_scenario_lookup_table_assignments(
        self, project_id: str, scenario_id: str, filters: Optional[dict[str, str]] = None
    ) -> ItemList:
        """
        Returns the lookup-table assignments for a specific scenario: one entry per column,
        qualifier and lookup table, with its `wellIds`.

        `filters` take `column` (one column), `qualifierName` and `incrementalIndex` (omitted or 0
        reads each well's base row). A comma-joined `column` (`forecast,capex`) answers 400; the
        route takes `capex`, `dates`, `expenses`, `ownershipReversion`, `pricing`, `differentials`,
        `productionTaxes`, `productionVsFit`, `reservesCategory`, `risking`, `operations`,
        `streamProperties`, `forecast`, `schedule` and `pSeries`, and answers 400 for another
        column. A `qualifierName` the scenario does not have in that column answers 400
        (`QualifierNotFound`); `Default` is accepted in every column.

        Without `qualifierName` the read returns only the column's **active** qualifier (the one
        selected in the UI), not every qualifier (seen on the `forecast` column). Pass `qualifierName` to
        read a given qualifier.

        https://docs.api.combocurve.com/api/get-scenario-lookup-tables-assignments
        """
        url = self.get_scenario_lookup_table_assignments_url(project_id, scenario_id, filters)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)

    # Provenance: the type-curve lookup table in the forecast column was verified live 2026-11-12. The replaced forecast
    # model assignment was observed live 2026-11-12. The `ForecastNotFound` refusal of a lookup-table id by
    # `put_scenario_model_assignments` was recorded in the same change (3.1.0) with no date of its own.
    def put_scenario_lookup_table_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Creates or updates lookup-table assignments for a specific scenario. Each entry of `data`
        has `column`, `lookUpTableId`, `wellIds`, `qualifierName` and optionally
        `incrementalIndex`. The route documents at most 500 entries per request, and this method sends
        one request: a longer or an empty `data` raises `ValueError` before anything is sent. It does not
        split `data` (a failed later batch would leave the earlier ones applied): split it yourself. The 207
        answers each record on its own.

        **Type curves in the forecast column use this route**: `column: 'forecast'` with the id
        of a Type Curve V2 lookup table (`get_type_curve_lookup_tables`).
        `put_scenario_model_assignments` refuses a lookup-table id (`ForecastNotFound`).

        A forecast-column lookup-table assignment replaces the well's forecast model assignment in
        that qualifier: `get_scenario_model_assignments` no longer lists it.

        https://docs.api.combocurve.com/api/put-scenario-lookup-tables-assignments

        Example data:
        [
            {
                "column": "dates",
                "lookUpTableId": "5e272d38b78910dd2a1bd691",
                "wellIds": [
                    "string"
                ],
                "qualifierName": "string",
                "incrementalIndex": 123
            }
        ]

        Example response:
        {
            "generalErrors": [
                {
                    "name": "Example",
                    "message": "string",
                    "location": "string"
                }
            ],
            "results": [
                {
                    "status": "string",
                    "code": 123,
                    "name": "Example",
                    "id": "5e272d38b78910dd2a1bd691",
                    "errors": [
                        {
                            "name": "Example",
                            "message": "string",
                            "location": "string"
                        }
                    ]
                }
            ],
            "failedCount": 123,
            "successCount": 123
        }
        """
        self._require_at_most(len(data), MAX_LOOKUP_TABLE_ASSIGNMENT_RECORDS, 'data', 'records')
        url = self.get_scenario_lookup_table_assignments_url(project_id, scenario_id)
        return cast('list[WriteResponse]', self._put_items(url, data))

    def get_scenario_lookup_table_assignment_by_id(
        self,
        project_id: str,
        scenario_id: str,
        lookup_table_id: str,
        filters: Optional[dict[str, str]] = None,
    ) -> Item:
        """
        Returns the first assignment of a specific lookup table in a scenario. `filters` take
        `column`, `qualifierName` and `incrementalIndex`, as `get_scenario_lookup_table_assignments`.

        The route answers a list. Without `qualifierName` it holds one qualifier per column (most
        likely the active one; see `get_scenario_lookup_table_assignments`), and an empty list
        raises `IndexError` here.

        https://docs.api.combocurve.com/api/get-scenario-lookup-tables-assignments-by-id
        """
        url = self.get_scenario_lookup_table_assignment_by_id_url(project_id, scenario_id, lookup_table_id, filters)
        assignments = self._get_items(url)
        return assignments[0]

    # Provenance: the 207 envelope was verified live 2026-12-08.
    def delete_scenario_lookup_table_assignment_by_id(
        self,
        project_id: str,
        scenario_id: str,
        lookup_table_id: str,
        well_ids: Sequence[str],
        incremental_index: Optional[int] = None,
        qualifier_name: Optional[str] = None,
    ) -> WriteResponse:
        """
        Unassigns `well_ids` (max 500) from a specific lookup table in a scenario. Clears each
        well's base row, or its `incremental_index` row when given, in the qualifier
        `qualifier_name`; without it, in the active qualifier of each column.

        Returns the 207 envelope (`successCount`, `failedCount`, `results`), one result per well
        (ComboCurve 48.1). A cleared well is
        `{"status": "Deleted", "code": 200, "id": ..., "cleared": [{"column": ..., "qualifierName": ...}]}`;
        a well that does not hold the table in the targeted qualifier is `code` 404
        (`LookupTableNotAssigned`); an id that is not a well is `code` 400. Check `failedCount`.
        Until 3.3.x this route answered 204 with `X-Delete-Count` and this method returned the
        headers; the API changed in 48.1, so a caller that read `X-Delete-Count` must read the
        envelope instead.

        The whole request fails (raised as `requests.HTTPError`, nothing cleared) when
        `qualifier_name` names no qualifier of the scenario (404 `QualifierNotFound`) or a body
        entry is not an ObjectId (400). `well_ids` is required (3.1.0): the route refuses a request
        without them. A blank `qualifier_name` is refused before sending: the route could read it
        as absent and clear the active qualifier instead.

        https://docs.api.combocurve.com/api/delete-scenario-lookup-tables-assignments

        Example data:
        [
            "string"
        ]
        """
        well_id_list = self._require_id_sequence(well_ids, 'well_ids')
        self._require_at_most(len(well_id_list), MAX_LOOKUP_TABLE_UNASSIGN_WELLS, 'well_ids', 'ids')
        filters = _lookup_table_unassign_filters(incremental_index, qualifier_name)
        url = self.get_scenario_lookup_table_assignment_by_id_url(project_id, scenario_id, lookup_table_id, filters)
        # One request, not `_delete_responses`: its body is an `ItemList` it would chunk, and this
        # route's body is a list of id strings capped above.
        return cast('WriteResponse', self._send_for_item('delete', url, well_id_list))


post_put_scenarios_response = """
        Example data:
        [
            {
                "id": "5e272d38b78910dd2a1bd691",
                "name": "Example"
            }
        ]

        Example response:
        {
            "generalErrors": [
                {
                    "name": "Example",
                    "message": "string",
                    "location": "string"
                }
            ],
            "results": [
                {
                    "status": "string",
                    "code": 123,
                    "id": "5e272d38b78910dd2a1bd691",
                    "errors": [
                        {
                            "name": "Example",
                            "message": "string",
                            "location": "string"
                        }
                    ]
                }
            ],
            "failedCount": 123,
            "successCount": 123
        }
"""

post_put_scenario_combos_response = """
        Example data:
        [
            {
                "savedName": "string",
                "combos": [
                    {
                        "comboName": "string",
                        "qualifiers": [
                            {
                                "assumption": "string",
                                "qualifierName": "string"
                            }
                        ],
                        "selected": true,
                        "facilityNetworkName": "string"
                    }
                ]
            }
        ]

        Example response:
        {
            "failedCount": 123,
            "generalErrors": [
                {
                    "chosenID": "string",
                    "location": "string",
                    "message": "string",
                    "name": "Example"
                }
            ],
            "results": [
                {
                    "chosenID": "string",
                    "code": 123,
                    "status": "string"
                }
            ],
            "successCount": 123
        }
"""

post_put_scenario_qualifiers_response = """
        Example data:
        [
            {
                "econModel": "string",
                "name": "Example",
                "newName": "string"
            }
        ]

        Example response:
        {
            "failedCount": 123,
            "generalErrors": [
                {
                    "chosenID": "string",
                    "location": "string",
                    "message": "string",
                    "name": "Example"
                }
            ],
            "results": [
                {
                    "chosenID": "string",
                    "code": 123,
                    "status": "string"
                }
            ],
            "successCount": 123
        }
"""

post_put_scenario_wells_response = """
        Example data:
        [
            "string"
        ]

        Example response:
        {
            "failedCount": 123,
            "generalErrors": [
                {
                    "chosenID": "string",
                    "location": "string",
                    "message": "string",
                    "name": "Example"
                }
            ],
            "results": [
                {
                    "chosenID": "string",
                    "code": 123,
                    "status": "string"
                }
            ],
            "successCount": 123
        }
"""

Scenarios.post_scenarios.__doc__ += post_put_scenarios_response  # type: ignore [operator]
Scenarios.put_scenarios.__doc__ += post_put_scenarios_response  # type: ignore [operator]

Scenarios.post_scenario_combos.__doc__ += post_put_scenario_combos_response  # type: ignore [operator]
Scenarios.put_scenario_combos.__doc__ += post_put_scenario_combos_response  # type: ignore [operator]

Scenarios.post_scenario_qualifiers.__doc__ += post_put_scenario_qualifiers_response  # type: ignore [operator]
Scenarios.put_scenario_qualifiers.__doc__ += post_put_scenario_qualifiers_response  # type: ignore [operator]

Scenarios.post_scenario_wells.__doc__ += post_put_scenario_wells_response  # type: ignore [operator]
Scenarios.put_scenario_wells.__doc__ += post_put_scenario_wells_response  # type: ignore [operator]
