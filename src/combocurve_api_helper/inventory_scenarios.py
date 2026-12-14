from collections.abc import Sequence
from typing import Optional, Union, cast

from requests.structures import CaseInsensitiveDict

from ._assignment_requests import (
    _lookup_table_unassign_filters,
    _qualifier_delete_filters,
    _require_assignment_delete,
    _require_assignment_put,
)
from .base import APIBase, Item, ItemList, QueryFilters, WriteResponse

# The documented page size of the scenario list ("a page holds at most 25 scenarios").
GET_LIMIT = 25
# The documented maximum of `take` on the econ-model and model assignment grids (1-500).
GET_LIMIT_ASSIGNMENTS = 500
# The release note (2026-12): a write takes up to 10 inventory scenarios. It is the body length of the
# scenario POST. Each record succeeds or fails alone, so the POST is split into requests of this size.
MAX_INVENTORY_SCENARIO_RECORDS = 10
# The documented number of plan ids of one "add plans" request ("Send 1 to 500 plan ids").
MAX_INVENTORY_SCENARIO_PLAN_IDS = 500
# The documented maximum body length of the econ-model and model assignment PUT and DELETE.
MAX_INVENTORY_ECON_MODEL_ASSIGNMENT_RECORDS = 500
MAX_INVENTORY_MODEL_ASSIGNMENT_RECORDS = 500
# The documented maximum body length of the lookup-table assignment PUT.
MAX_INVENTORY_LOOKUP_TABLE_ASSIGNMENT_RECORDS = 500
# The documented maximum body length (well ids) of the lookup-table unassign.
MAX_INVENTORY_LOOKUP_TABLE_UNASSIGN_WELLS = 500
# The release note (2026-12): at most 20 qualifier names per qualifier DELETE.
MAX_INVENTORY_QUALIFIER_DELETE_NAMES = 20


# Provenance: 2026-12-08. One tenant answered every inventory route with 404 "Not Found"; another answered the
# list and count calls with 200 but held no inventory objects, so no other route was exercised.
class InventoryScenarios(APIBase):
    """
    Inventory scenarios of a project (ComboCurve release 48.1): scenarios built from inventory plans, which
    can hold proposed wells. A regular scenario is not found by these routes, and the regular scenario
    routes do not find an inventory scenario.

    Econ model names in the assignment grid (`model`) and in a qualifier (`econModel`) are the camelCase
    form (`fluidModel`, `ownershipReversion`), as on regular scenarios.

    Only the list and count calls have answered live, and they found no inventory objects, so the behavior
    below is the Postman collection's and the release note's, not verified live.
    """

    ######
    # URLs
    ######

    def get_inventory_scenarios_url(self, project_id: str, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for the inventory scenarios of a project. `filters` take `name`, `createdAt`,
        `updatedAt`, `sort`, `skip`, `take` and `cursor`.
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/inventory/scenarios'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_inventory_scenario_by_id_url(self, project_id: str, scenario_id: str) -> str:
        """
        Returns the API url for one inventory scenario from its id.
        """
        return f'{self.get_inventory_scenarios_url(project_id)}/{scenario_id}'

    def get_inventory_scenario_plans_url(self, project_id: str, scenario_id: str) -> str:
        """
        Returns the API url for the plans of an inventory scenario (the "add plans" route).
        """
        return f'{self.get_inventory_scenario_by_id_url(project_id, scenario_id)}/plans'

    def get_inventory_scenario_econ_model_assignments_url(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the econ-model assignment grid of an inventory scenario. A sequence value
        in `filters` (`wellId`) repeats its key.
        """
        url = f'{self.get_inventory_scenario_by_id_url(project_id, scenario_id)}/assignments/econ-models'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_inventory_scenario_model_assignments_url(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the forecast and p-series assignments of an inventory scenario. A sequence
        value in `filters` (`wellId`) repeats its key; `addWellsToForecast` is a flag of the PUT.
        """
        url = f'{self.get_inventory_scenario_by_id_url(project_id, scenario_id)}/assignments/models'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_inventory_scenario_lookup_table_assignments_url(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the lookup-table assignments of an inventory scenario.
        """
        url = f'{self.get_inventory_scenario_by_id_url(project_id, scenario_id)}/assignments/lookup-tables'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_inventory_scenario_lookup_table_assignment_by_id_url(
        self, project_id: str, scenario_id: str, lookup_table_id: str, filters: Optional[QueryFilters] = None
    ) -> str:
        """
        Returns the API url for the assignments of one lookup table in an inventory scenario.
        """
        base_url = self.get_inventory_scenario_lookup_table_assignments_url(project_id, scenario_id)
        url = f'{base_url}/{lookup_table_id}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_inventory_scenario_qualifiers_url(
        self,
        project_id: str,
        scenario_id: str,
        econ_name: Optional[str] = None,
        filters: Optional[QueryFilters] = None,
    ) -> str:
        """
        Returns the API url for the qualifiers of an inventory scenario, optionally of one econ name
        (`econName`). `filters` are added to the query (`econNames` and `qualifierNames` of the delete).

        `econ_name` is matched, without case, against every form of `econModels.json` (PascalCase, camelCase or
        kebab) and sent in its camelCase form; an unknown name raises `ValueError` (left out, the read would return
        every qualifier). Every known type is sent, those without `hasQualifiers` included: that list comes from a
        probe of a regular scenario's qualifier route, and this route was not probed.
        """
        url = f'{self.get_inventory_scenario_by_id_url(project_id, scenario_id)}/qualifiers'
        query_filters = dict(filters or {})
        if econ_name is not None:
            query_filters['econName'] = self._qualifier_econ_name(econ_name, require_qualifiers=False)
        if not query_filters:
            return url

        url += self._build_params_string(query_filters)
        return url

    ###########
    # API calls
    ###########

    # Inventory scenarios

    def get_inventory_scenarios(self, project_id: str, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns the inventory scenarios of a project, each with its `id`, `name`, `planIds`, `createdAt`
        and `updatedAt`. Regular scenarios are not included.

        The route pages by cursor by default, 25 scenarios a page (the documented maximum); every page is
        followed. `filters` take `name`, `createdAt`, `updatedAt`, `sort` (one field, `-` prefix for
        descending), `skip` and `cursor` (not together). The scenarios are returned in the order the API
        sends them (oldest first by default); they are not re-sorted, because the key order of the live
        payload is not verified.

        https://docs.api.combocurve.com/api/get-project-inventory-scenarios
        """
        url = self.get_inventory_scenarios_url(project_id, filters)
        return self._get_items(url, {'take': GET_LIMIT})

    def count_inventory_scenarios(self, project_id: str, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of inventory scenarios of a project matching `filters` (`name`, `createdAt`,
        `updatedAt`), from the `X-Query-Count` header of a HEAD request.

        https://docs.api.combocurve.com/api/head-project-inventory-scenarios
        """
        return self._count_items(self.get_inventory_scenarios_url(project_id, filters))

    def post_inventory_scenarios(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates inventory scenarios from inventory plans. Each record of `data` has a `name` and its
        `planIds`; the scenario holds the wells of its plans, proposed wells included, and each well gets an
        assignment. Names are unique in the project (regular scenarios included) and across the request.
        A plan that is not in the project, or has no wells, fails its record.

        The route takes at most 10 records per request (the release note's write limit). A record that
        fails is reported and the others are written, so a longer `data` is split into requests of 10 and
        one envelope is returned per request, in order. A name repeated across two requests is caught by
        the server's project-wide uniqueness check, not by the request-level one. An empty `data` raises
        `ValueError` before any request.

        https://docs.api.combocurve.com/api/post-project-inventory-scenarios
        """
        url = self.get_inventory_scenarios_url(project_id)
        return cast('list[WriteResponse]', self._post_items(url, data, chunksize=MAX_INVENTORY_SCENARIO_RECORDS))

    def get_inventory_scenario_by_id(self, project_id: str, scenario_id: str) -> Item:
        """
        Returns one inventory scenario from its id. A regular scenario, or a scenario of another project,
        is not found (404).

        https://docs.api.combocurve.com/api/get-project-inventory-scenario-by-id
        """
        url = self.get_inventory_scenario_by_id_url(project_id, scenario_id)
        return self._get_items(url)[0]

    def delete_inventory_scenario_by_id(self, project_id: str, scenario_id: str) -> CaseInsensitiveDict[str]:
        """
        Deletes one inventory scenario with its assignments. A blank `scenario_id` is refused with
        `ValueError` before any request, so the delete cannot reach the collection route. A regular
        scenario, or a scenario of another project, is not found (404).

        https://docs.api.combocurve.com/api/delete-project-inventory-scenario-by-id

        Returns the headers of the 204 response.
        """
        url = self.get_inventory_scenario_by_id_url(project_id, scenario_id)
        return self._delete_headers(url)

    def post_inventory_scenario_plans(self, project_id: str, scenario_id: str, plan_ids: Sequence[str]) -> Item:
        """
        Adds the wells of inventory plans to an inventory scenario and gives each new well an assignment.
        `plan_ids` holds 1 to 500 ids. The request is all or nothing: a plan already in the scenario, or a
        plan with no wells, is refused and nothing is added. A regular scenario is not found.

        An empty `plan_ids`, an empty id, or more than 500 ids raises `ValueError` before any request. The
        method sends one request and does not split a longer list, because the route is all or nothing and
        a second request could leave the first applied.

        https://docs.api.combocurve.com/api/post-project-inventory-scenario-plans

        Returns the result record (`status`, `code`, `id`, `errors`).
        """
        plan_id_list = self._require_id_sequence(plan_ids, 'plan_ids')
        self._require_at_most(len(plan_id_list), MAX_INVENTORY_SCENARIO_PLAN_IDS, 'plan_ids', 'ids')
        url = self.get_inventory_scenario_plans_url(project_id, scenario_id)
        return self._send_for_item('post', url, {'planIds': plan_id_list})

    # Econ-model assignments

    def get_inventory_scenario_econ_model_assignments(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the econ-model assignment grid of an inventory scenario: one entry per well, each listing
        its `assumptions` (econ column and, per column, the qualifierName -> econModelId assignments).
        Forecast and p-series assignments are on `get_inventory_scenario_model_assignments`.

        `filters` take `model` (camelCase econ model name), `qualifierName`, `wellId`, `incrementalIndex`
        (omitted or 0 reads each well's base row), `take` (1-500), `skip` and `cursor` (not together).
        `wellId` may be a list of well ids, sent as repeated keys; the route takes at most 100, so a
        longer list is de-duplicated and split into requests of 100 and the rows are combined in request
        order (a `skip` or `cursor` with more than one batch raises `ValueError`). Pages of 500 rows are
        requested and every page is followed; the rows are returned in the order received.

        https://docs.api.combocurve.com/api/get-inventory-scenario-econ-model-assignments
        """
        return self._get_items_in_value_batches(
            lambda batch_filters: self.get_inventory_scenario_econ_model_assignments_url(
                project_id, scenario_id, batch_filters
            ),
            filters,
            'wellId',
            {'take': GET_LIMIT_ASSIGNMENTS},
        )

    def put_inventory_scenario_econ_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Assigns econ models to wells of an inventory scenario. Each record of `data` has `econModelId`,
        `model` (camelCase econ column), optionally `qualifierName` (without it the column's active
        qualifier is used) and `incrementalIndex`, and `wellIds` or `allWells`. Each record returns its own
        result; wells a record could not write are listed in its `errors` and the rest are written. A
        proposed well is written; a facility in `wellIds` is not (`NonWellEntityNotAssignable`), but an
        `allWells` record writes every row, facilities included.

        The route takes at most 500 records, 25,000 `wellIds` across them and 325,000
        scenario-well-assignments in total. This method sends one request and raises `ValueError` before
        sending for an empty `data`, more than 500 records, more than 25,000 `wellIds`, or a record that
        names no well. It does not split the request (a failed later request would leave the earlier ones
        applied): split `data` yourself. The 207 answers each record on its own. The 325,000 total is not
        checked here.

        https://docs.api.combocurve.com/api/put-inventory-scenario-econ-model-assignments
        """
        _require_assignment_put(data, MAX_INVENTORY_ECON_MODEL_ASSIGNMENT_RECORDS)
        url = self.get_inventory_scenario_econ_model_assignments_url(project_id, scenario_id)
        return cast('list[WriteResponse]', self._put_items(url, data))

    def delete_inventory_scenario_econ_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> CaseInsensitiveDict[str]:
        """
        Clears econ-model assignments of an inventory scenario. Each record of `data` has `model`,
        optionally `qualifierName` and `incrementalIndex`, `wellIds` or `allWells`, and optionally
        `econModelId` (then only slots holding that econ model are cleared). All or nothing: if any record
        or well is invalid (a facility in `wellIds` is), nothing is cleared. An `allWells` record clears
        every row, facilities included.

        Refused with `ValueError` before anything is sent: an empty `data`, more than 500 records (the
        route's maximum; one request, not split, because a second could leave the first applied), and a
        record without `allWells: true` whose `wellIds` is absent, empty, a bare `str` or holds an empty
        id, since an empty selection would widen the delete. Also refused: a record without a `model` that is
        a non-blank string, and a record whose `qualifierName` key is blank or null (leave the key out to name
        no qualifier).

        https://docs.api.combocurve.com/api/delete-inventory-scenario-econ-model-assignments

        Returns the headers of the 204 response.
        """
        _require_assignment_delete(data, MAX_INVENTORY_ECON_MODEL_ASSIGNMENT_RECORDS)
        url = self.get_inventory_scenario_econ_model_assignments_url(project_id, scenario_id)
        return self._delete_headers(url, data)

    # Model (forecast and p-series) assignments

    def get_inventory_scenario_model_assignments(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the forecast and p-series assignments of an inventory scenario: one row per well (and
        incremental index), each listing its `models` and, per model, the qualifierName -> modelId /
        series assignments. A well with no p-series assigned is evaluated at P50 by economics.

        `filters` take `model`, `qualifierName`, `wellId`, `incrementalIndex`, `take` (1-500), `skip` and
        `cursor`; `wellId` is batched by 100 as in `get_inventory_scenario_econ_model_assignments`, which
        also describes the paging. Rows are returned in the order received.

        https://docs.api.combocurve.com/api/get-inventory-scenario-model-assignments
        """
        return self._get_items_in_value_batches(
            lambda batch_filters: self.get_inventory_scenario_model_assignments_url(
                project_id, scenario_id, batch_filters
            ),
            filters,
            'wellId',
            {'take': GET_LIMIT_ASSIGNMENTS},
        )

    def put_inventory_scenario_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList, add_wells_to_forecast: bool = False
    ) -> list[WriteResponse]:
        """
        Assigns forecasts and p-series to wells of an inventory scenario. Each record of `data` has
        `model` (`forecast` or `pSeries`), optionally `qualifierName` and `incrementalIndex`, `wellIds` or
        `allWells`, and `modelId` (a forecast) or `series`. Each record returns its own result; wells a
        record could not write are listed in its `errors` and the rest are written.

        A proposed well is written for `pSeries`; a `forecast` record for a proposed well fails with
        `WellNotInForecast` (proposed wells are in no forecast, and `add_wells_to_forecast` cannot add
        them). A facility in `wellIds` is not written; an `allWells` record writes every row, facilities
        included.

        **With `add_wells_to_forecast=True` this also changes the forecast: ComboCurve adds the targeted
        wells it lacks to it.**

        Limits and refusals are those of `put_inventory_scenario_econ_model_assignments` (500 records,
        25,000 `wellIds`, one request, `ValueError` before sending).

        https://docs.api.combocurve.com/api/put-inventory-scenario-model-assignments
        """
        _require_assignment_put(data, MAX_INVENTORY_MODEL_ASSIGNMENT_RECORDS)
        filters: Optional[QueryFilters] = {'addWellsToForecast': 'true'} if add_wells_to_forecast else None
        url = self.get_inventory_scenario_model_assignments_url(project_id, scenario_id, filters)
        return cast('list[WriteResponse]', self._put_items(url, data))

    def delete_inventory_scenario_model_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> CaseInsensitiveDict[str]:
        """
        Clears forecast assignments of an inventory scenario. Each record of `data` has `model`,
        optionally `qualifierName` and `incrementalIndex`, `wellIds` or `allWells`, and optionally
        `modelId` (then only slots holding that forecast are cleared). P-series assignments cannot be
        cleared: assign another with `put_inventory_scenario_model_assignments`. All or nothing, as
        `delete_inventory_scenario_econ_model_assignments`, whose refusals (empty `data`, more than 500
        records, a record naming no well, a record without a non-blank string `model`, a `qualifierName`
        key that is blank or null) this method shares.

        https://docs.api.combocurve.com/api/delete-inventory-scenario-model-assignments

        Returns the headers of the 204 response.
        """
        _require_assignment_delete(data, MAX_INVENTORY_MODEL_ASSIGNMENT_RECORDS)
        url = self.get_inventory_scenario_model_assignments_url(project_id, scenario_id)
        return self._delete_headers(url, data)

    # Lookup-table assignments

    def get_inventory_scenario_lookup_table_assignments(
        self, project_id: str, scenario_id: str, filters: Optional[QueryFilters] = None
    ) -> ItemList:
        """
        Returns the lookup-table assignments of an inventory scenario: one entry per column, qualifier and
        lookup table, with its `wellIds`. `filters` take `column`, `qualifierName` and `incrementalIndex`
        (omitted or 0 reads each well's base row). Without `qualifierName` only the column's active
        qualifier is read (not necessarily `Default`).

        https://docs.api.combocurve.com/api/get-inventory-scenario-lookup-tables-assignments
        """
        url = self.get_inventory_scenario_lookup_table_assignments_url(project_id, scenario_id, filters)
        return self._get_items(url)

    def put_inventory_scenario_lookup_table_assignments(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Creates or updates lookup-table assignments of an inventory scenario. Each record of `data` has
        `column`, `lookUpTableId`, `wellIds`, optionally `qualifierName` and `incrementalIndex`. In the
        `forecast` column the table must be a type curve lookup table. A facility in `wellIds` fails its
        record (`NonWellEntityNotAssignable`).

        The route takes at most 500 records. This method sends one request and raises `ValueError` before
        sending for an empty or a longer `data`; it does not split (a failed later request would leave the
        earlier ones applied): split `data` yourself. The 207 answers each record on its own.

        https://docs.api.combocurve.com/api/put-inventory-scenario-lookup-tables-assignments
        """
        self._require_at_most(len(data), MAX_INVENTORY_LOOKUP_TABLE_ASSIGNMENT_RECORDS, 'data', 'records')
        url = self.get_inventory_scenario_lookup_table_assignments_url(project_id, scenario_id)
        return cast('list[WriteResponse]', self._put_items(url, data))

    def get_inventory_scenario_lookup_table_assignment_by_id(
        self,
        project_id: str,
        scenario_id: str,
        lookup_table_id: str,
        filters: Optional[QueryFilters] = None,
    ) -> ItemList:
        """
        Returns the assignments of one lookup table in an inventory scenario, as the list the route
        answers (one entry per column and qualifier). `filters` take `column`, `qualifierName` and
        `incrementalIndex`, as `get_inventory_scenario_lookup_table_assignments`.

        https://docs.api.combocurve.com/api/get-inventory-scenario-lookup-tables-assignments-by-id
        """
        url = self.get_inventory_scenario_lookup_table_assignment_by_id_url(
            project_id, scenario_id, lookup_table_id, filters
        )
        return self._get_items(url)

    # Provenance: the regular-scenario route (`delete_scenario_lookup_table_assignment_by_id`) answering this way was
    # verified live 2026-12-08.
    def delete_inventory_scenario_lookup_table_assignment_by_id(
        self,
        project_id: str,
        scenario_id: str,
        lookup_table_id: str,
        well_ids: Sequence[str],
        incremental_index: Optional[int] = None,
        qualifier_name: Optional[str] = None,
    ) -> WriteResponse:
        """
        Unassigns `well_ids` (1 to 500) from a lookup table in an inventory scenario. Clears each well's
        base row, or its `incremental_index` row when given. It clears the qualifier `qualifier_name` in
        each column that defines it; without it, each column's active qualifier (not necessarily
        `Default`).

        Per the collection the route always answers 207 with one result per well, in request order: 200
        if the well held the table in the targeted qualifier and it was cleared (`cleared` lists the
        column and qualifier), 404 if it did not, 400 if the id is a facility. The request fails with 404
        if `qualifier_name` is given and no column defines it, and with 400 if it is omitted and no column
        has an active qualifier.

        The same route on regular scenarios (`delete_scenario_lookup_table_assignment_by_id`) answers
        this way; a result is `{"status": "Deleted", "code": 200,
        "id": ..., "cleared": [{"column": ..., "qualifierName": ...}]}`.

        An empty `well_ids`, an empty id, more than 500 ids, a blank `qualifier_name` or a blank
        `lookup_table_id` raises `ValueError` before any request.

        https://docs.api.combocurve.com/api/delete-inventory-scenario-lookup-tables-assignments

        Returns the parsed 207 envelope; read the per-well outcomes from `results`.
        """
        well_id_list = self._require_id_sequence(well_ids, 'well_ids')
        self._require_at_most(len(well_id_list), MAX_INVENTORY_LOOKUP_TABLE_UNASSIGN_WELLS, 'well_ids', 'ids')
        filters = _lookup_table_unassign_filters(incremental_index, qualifier_name)
        url = self.get_inventory_scenario_lookup_table_assignment_by_id_url(
            project_id, scenario_id, lookup_table_id, filters
        )
        # One request, not `_delete_items`: its body is a list of id strings, which it would chunk as records.
        return cast('WriteResponse', self._send_for_item('delete', url, well_id_list))

    # Qualifiers

    def get_inventory_scenario_qualifiers(
        self, project_id: str, scenario_id: str, econ_name: Optional[str] = None
    ) -> Item:
        """
        Returns the qualifiers of an inventory scenario, grouped by econ model (camelCase keys), or those
        of one `econ_name`.

        https://docs.api.combocurve.com/api/get-inventory-scenario-qualifiers
        """
        url = self.get_inventory_scenario_qualifiers_url(project_id, scenario_id, econ_name)
        return self._get_items(url)[0]

    def post_inventory_scenario_qualifiers(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Adds qualifiers to an inventory scenario. Each record of `data` has `econModel` (camelCase) and
        `name`. An empty `data` raises `ValueError` before any request.

        https://docs.api.combocurve.com/api/post-inventory-scenario-qualifiers
        """
        url = self.get_inventory_scenario_qualifiers_url(project_id, scenario_id)
        return cast('list[WriteResponse]', self._post_items(url, data))

    def put_inventory_scenario_qualifiers(
        self, project_id: str, scenario_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Renames qualifiers of an inventory scenario. Each record of `data` has `econModel` (camelCase),
        `name` (the current name) and `newName`. An empty `data` raises `ValueError` before any request.

        https://docs.api.combocurve.com/api/put-inventory-scenario-qualifiers
        """
        url = self.get_inventory_scenario_qualifiers_url(project_id, scenario_id)
        return cast('list[WriteResponse]', self._put_items(url, data))

    # Provenance: on regular scenarios a comma-joined value read as one name, verified live 2026-12-08.
    def delete_inventory_scenario_qualifiers(
        self,
        project_id: str,
        scenario_id: str,
        econ_names: Union[str, Sequence[str]],
        qualifier_names: Union[str, Sequence[str]],
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes qualifiers of an inventory scenario: each name of `qualifier_names` in each column of
        `econ_names` (camelCase econ names). Each argument is a sequence of names, one name, or names
        joined with `,` (split here), sent as one repeated query key per name, as
        `delete_scenario_qualifiers` does: on regular scenarios a comma-joined value is read as one
        name.

        Refused with `ValueError` before any request: either argument empty or holding an empty name (a
        blank filter could widen the delete), and more than 20 names in either (the release note's limit;
        the method sends one request and does not split).

        https://docs.api.combocurve.com/api/delete-inventory-scenario-qualifiers

        Returns the headers of the 204 response.
        """
        filters = _qualifier_delete_filters(econ_names, qualifier_names, MAX_INVENTORY_QUALIFIER_DELETE_NAMES)
        url = self.get_inventory_scenario_qualifiers_url(project_id, scenario_id, filters=filters)
        return self._delete_headers(url)
