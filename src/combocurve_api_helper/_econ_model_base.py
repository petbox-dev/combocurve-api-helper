from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Optional, Union, cast

from requests import Response

from .base import LIST_SORT_ORDER, WELL_FILTER_LIMIT, APIBase, Item, ItemList, QueryFilters, WriteResponse

GET_LIMIT = 200
# Page sizes above `GET_LIMIT` for the econ-model types whose list route takes more, keyed by `econModelType`.
# Provenance: dev, 2026-12-14 (read-only GETs): the project and company production-taxes lists answered `take=5000`
# with 200 and `take=5001` with 400 "`5001` is out of the valid range. Must be between 1 and 5000".
GET_LIMIT_BY_ECON_MODEL_TYPE: Mapping[str, int] = MappingProxyType({'ProductionTaxes': 5000})


def _get_limit_for_econ_model_type(econ_model_type: str) -> int:
    """The page size of the econ-model list of `econ_model_type`, named in any form (`APIBase._econ_model_entry`:
    `ProductionTaxes`, `productiontaxes`, `production-taxes`): `GET_LIMIT_BY_ECON_MODEL_TYPE` read by the canonical
    `econModelType`, else `GET_LIMIT`. Shared by the project and company by-type reads."""
    canonical = APIBase._econ_model_entry(econ_model_type)['econModelType']
    return GET_LIMIT_BY_ECON_MODEL_TYPE.get(canonical, GET_LIMIT)


POST_LIMIT = 500  # econ-model records per POST (C# SDK docs, read 2026-12-08)
PUT_LIMIT = 500  # econ-model records per PUT (C# SDK docs, read 2026-12-08)
ASSIGNMENT_WRITE_LIMIT = 500  # assignment records per POST/PUT (C# SDK docs, read 2026-12-08)


class _EconModelMethodsBase(APIBase):
    """
    Generic, type-parameterized econ-model delegates shared by every per-type
    method in `_GeneratedModelMethods`. These are the non-per-type endpoints:
    list all econ models, list/get/assignments by an explicit `econModelType`,
    and the assignment write generics (POST/PUT/DELETE). The generated per-type
    methods call these via `self.<generic>`, so they live on a shared base
    (rather than a Protocol) to type-check cleanly.
    """

    ######
    # URLs
    ######

    def get_econ_models_url(self, project_id: str, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url of econ models for a specific project id.
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/econ-models'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_econ_model_by_id_url(self, project_id: str, model_id: str) -> str:
        """
        Returns the API url of one econ model of any type for a specific project id.
        """
        return f'{self.get_econ_models_url(project_id)}/{model_id}'

    def get_econ_models_by_type_url(
        self, project_id: str, econ_model_type: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url of econ models for a specific project id and model
        type. Allows `econModelType` passed as a parameter rather than calling
        a different function for each model type.
        """
        route = self._econ_model_route(econ_model_type)
        url = f'{self.API_BASE_URL}/projects/{project_id}/econ-models/{route}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_econ_model_by_type_by_id_url(
        self, project_id: str, econ_model_type: str, model_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url of a sepcific econ model for a specific project id
        and model type. Allows `econModelType` passed as a parameter rather
        than calling a different function for each model type.
        """
        base_url = self.get_econ_models_by_type_url(project_id, econ_model_type)
        url = f'{base_url}/{model_id}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_econ_model_assignments_by_type_by_id_url(
        self,
        project_id: str,
        econ_model_type: str,
        model_id: str,
        filters: Optional[QueryFilters] = None,
    ) -> str:
        """
        Returns the API url for assignments of a sepcific econ model for a
        specific project id and model type. Allows `econModelType` passed as a
        parameter rather than calling a different function for each model type.
        A sequence value in `filters` repeats its key (the DELETE `wells`).
        """
        # The {econName} path segment is the kebab `route`, not the PascalCase type (`_econ_model_route`).
        route = self._econ_model_route(econ_model_type)
        url = f'{self.API_BASE_URL}/projects/{project_id}/econ-models/{route}/{model_id}/assignments'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    ###########
    # API calls
    ###########

    def get_econ_models(self, project_id: str, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of econ models.
        """
        url = self.get_econ_models_url(project_id, filters)
        params = {'take': GET_LIMIT}
        econ_models = self._get_items(url, params)

        return self._keysort(econ_models, LIST_SORT_ORDER)

    def count_econ_models(self, project_id: str, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of econ models of every type in a project matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-econ-models
        """
        return self._count_items(self.get_econ_models_url(project_id, filters))

    # Provenance: verified live 2026-09-29: a Capex model came back without `otherCapex`.
    def get_econ_model_by_id(self, project_id: str, model_id: str) -> Item:
        """
        Returns the HEADER of one econ model of any type from its id, without knowing its type:
        `id`, `name`, `unique`, `well`, `createdBy`, `lastUpdatedBy`, `createdAt`, `updatedAt` and
        `econModelType` -- NOT its assumption body. Use it to learn `econModelType`, then read the
        full model with `get_econ_model_by_type_by_id`.

        https://docs.api.combocurve.com/api/get-econ-model-by-id
        """
        url = self.get_econ_model_by_id_url(project_id, model_id)
        econ_model = self._get_items(url)

        return econ_model[0]

    def get_econ_models_by_type(
        self, project_id: str, econ_model_type: str, filters: Optional[dict[str, str]] = None
    ) -> ItemList:
        """
        Returns a list of econ models by type. Allows `econModelType` passed as
        a parameter rather than calling a different function for each model
        type. `econ_model_type` may be in any form (`ProductionTaxes`, `productionTaxes`, `production-taxes`);
        the page size is the type's (`GET_LIMIT_BY_ECON_MODEL_TYPE`: 5,000 for production taxes, else 200).
        """
        url = self.get_econ_models_by_type_url(project_id, econ_model_type, filters)
        params = {'take': _get_limit_for_econ_model_type(econ_model_type)}
        econ_models = self._get_items(url, params)

        return self._keysort(econ_models, LIST_SORT_ORDER)

    def count_econ_models_by_type(
        self, project_id: str, econ_model_type: str, filters: Optional[dict[str, str]] = None
    ) -> int:
        """
        Returns the number of econ models of `econ_model_type` in a project matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).
        """
        return self._count_items(self.get_econ_models_by_type_url(project_id, econ_model_type, filters))

    def get_econ_model_by_type_by_id(self, project_id: str, econ_model_type: str, model_id: str) -> Union[Item, None]:
        """
        Returns a specific econ model from its type and id. Allows
        `econModelType` passed as a parameter rather than calling a different
        function for each model type.
        """
        url = self.get_econ_model_by_type_by_id_url(project_id, econ_model_type, model_id)
        econ_model = self._get_items(url)

        return econ_model[0]

    def post_econ_models_by_type(self, project_id: str, econ_model_type: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates econ models of a specific type. Allows `econModelType` passed as
        a parameter rather than calling a different function for each model type.

        A `data` of more than 500 econ models is sent in requests of 500, one envelope per request.
        """
        url = self.get_econ_models_by_type_url(project_id, econ_model_type)
        return cast('list[WriteResponse]', self._post_items(url, data, POST_LIMIT))

    def put_econ_models_by_type(self, project_id: str, econ_model_type: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts econ models of a specific type. Allows `econModelType` passed as
        a parameter rather than calling a different function for each model type.

        A `data` of more than 500 econ models is sent in requests of 500, one envelope per request.
        """
        url = self.get_econ_models_by_type_url(project_id, econ_model_type)
        return cast('list[WriteResponse]', self._put_items(url, data, PUT_LIMIT))

    def delete_econ_model_by_type_by_id(self, project_id: str, econ_model_type: str, model_id: str) -> list[Response]:
        """
        Deletes a specific econ model by type + id. Allows `econModelType`
        passed as a parameter rather than calling a different function for each
        model type.
        """
        url = self.get_econ_model_by_type_by_id_url(project_id, econ_model_type, model_id)
        return self._delete_responses(url, data=[])

    def get_econ_model_assignments_by_type_by_id(
        self, project_id: str, econ_model_type: str, model_id: str, filters: Optional[QueryFilters] = None
    ) -> Union[ItemList, None]:
        """
        Returns the assignments of one econ model, from its type and id, or `None` when it has none.
        Allows `econModelType` passed as a parameter rather than calling a different function for
        each model type.

        `filters` take the query keys the route documents: `wells` and `scenarios` (the same keys as
        `count_econ_model_assignments_by_type_by_id`, so a filtered count has a matching list), plus
        `sort`, `skip` and `take`. A `take` in `filters` sets the page size; without it the API's
        default page size is used. The rows are returned in the order received.

        https://docs.api.combocurve.com/api/get-econ-models-assignments-read

        Example response:
        [
            {
                "qualifierName": "string",
                "scenario": "string",
                "wells": [
                    "string"
                ]
            }
        ]
        """
        url = self.get_econ_model_assignments_by_type_by_id_url(project_id, econ_model_type, model_id, filters)
        assignments = self._get_items(url)

        if len(assignments) == 0:
            return None

        return assignments

    def count_econ_model_assignments_by_type_by_id(
        self, project_id: str, econ_model_type: str, model_id: str, filters: Optional[QueryFilters] = None
    ) -> int:
        """
        Returns the number of assignments of one econ model (filters: `wells`, `scenarios`) matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-econ-models-assignments-count
        """
        return self._count_items(
            self.get_econ_model_assignments_by_type_by_id_url(project_id, econ_model_type, model_id, filters)
        )

    def post_econ_model_assignments_by_type_by_id(
        self, project_id: str, econ_model_type: str, model_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Create assignments for a specific econ model (by type + id).

        A `data` of more than 500 records is refused with `ValueError` before any request, not split: a
        split write can leave its earlier requests applied when a later one fails.
        """
        self._require_at_most(len(data), ASSIGNMENT_WRITE_LIMIT, 'data', 'records')
        url = self.get_econ_model_assignments_by_type_by_id_url(project_id, econ_model_type, model_id)
        return cast('list[WriteResponse]', self._post_items(url, data))

    def put_econ_model_assignments_by_type_by_id(
        self, project_id: str, econ_model_type: str, model_id: str, data: ItemList
    ) -> list[WriteResponse]:
        """
        Upsert assignments for a specific econ model (by type + id).

        A `data` of more than 500 records is refused with `ValueError` before any request, not split: a
        split write can leave its earlier requests applied when a later one fails.
        """
        self._require_at_most(len(data), ASSIGNMENT_WRITE_LIMIT, 'data', 'records')
        url = self.get_econ_model_assignments_by_type_by_id_url(project_id, econ_model_type, model_id)
        return cast('list[WriteResponse]', self._put_items(url, data))

    # Provenance: verified live 2026-11-21: the 400 to a comma-joined `wells`, the delete of both wells with repeated
    # keys (`X-Delete-Count: 2`), the 400 to a blank `wells=` that deletes nothing, and the 400 at 101 ids and 431 at
    # 500 ids.
    def delete_econ_model_assignments_by_type_by_id(
        self,
        project_id: str,
        econ_model_type: str,
        model_id: str,
        scenario_id: str,
        qualifier_name: Optional[str] = None,
        wells: Union[str, Sequence[str], None] = None,
        all_wells: Optional[bool] = None,
        incremental_index: Optional[int] = None,
    ) -> list[Response]:
        """Delete assignments for a specific econ model (by type + id).

        Unlike POST/PUT on the same route, DELETE takes query parameters, not
        a JSON body: `scenarioId` is required; `qualifierName`, `wells`, and
        `allWells` are optional filters narrowing which assignments are
        removed. Confirmed against the official ComboCurve Postman
        collection.

        `incremental_index` (sent as `incrementalIndex`) names the incremental row to clear; omitted or `0`
        clears the base row of each well. A value that is not a whole number of 0 or more (a `bool`
        included) is refused with `ValueError` before any request. Documented by ComboCurve's C# SDK; not
        verified live.

        ComboCurve's C# SDK says `qualifierName` is required for every type except general options. This
        method still allows `qualifier_name=None` and then sends no `qualifierName`; whether the route
        refuses that or unassigns in every qualifier is not verified live.

        `wells` accepts either a sequence of well-id strings or a string of
        one id or several joined with `,` (kept for backward compatibility).
        Both are sent as one repeated `wells` key per id (`wells=a&wells=b`):
        the route refuses a comma-joined value with 400 `RequestStructureError`
        (`` `a,b` is not a valid ObjectId ``), and deletes both wells with the
        repeated keys (`X-Delete-Count: 2`).
        The comma-joined form this method sent before was refused for two wells.

        A `wells` that names no well is refused with `ValueError` before
        anything is sent: an empty sequence, a sequence holding an empty id, an
        empty string, or a string with an empty element between commas (`','`,
        `'a,'`). Each would send a blank well id; the route answers a blank
        `wells=` with 400 `RequestStructureError` (`` `` is not a valid
        ObjectId ``) and deletes nothing. Leave `wells` as `None` to send no
        well filter. The whitespace around each id is stripped. A blank `scenario_id`, or a blank `qualifier_name`
        (leave it `None` for every qualifier), is refused the same way: the
        route may read it as absent and unassign more.

        At most 100 well ids per call: the route answers 101 with 400
        `RequestStructureError` (`` `[object Object]` is not a valid
        ObjectId ``) and 500 with 431. A
        longer `wells` raises `ValueError` before anything is sent; it is not
        split, so a call never leaves part of the list unassigned. Call once
        per 100 ids. The per-type `delete_<type>_assignments_by_id` wrappers
        call this method, so the same limit applies to them.

        https://docs.api.combocurve.com/api/delete-econ-model-assignment-delete"""
        # A blank `scenarioId` or `qualifierName` the route may read as absent would widen the unassign.
        filters: dict[str, Union[str, Sequence[str]]] = {
            'scenarioId': self._require_nonblank_id(scenario_id, 'scenario_id')
        }
        qualifier = self._optional_nonblank_name(qualifier_name, 'qualifier_name')
        if qualifier is not None:
            filters['qualifierName'] = qualifier

        if wells is not None:
            well_ids = self._split_ids(wells, 'wells')
            self._require_at_most(len(well_ids), WELL_FILTER_LIMIT, 'wells', 'well ids')
            filters['wells'] = well_ids

        if all_wells is not None:
            filters['allWells'] = str(all_wells).lower()

        if incremental_index is not None:
            filters['incrementalIndex'] = str(self._require_whole_number(incremental_index, 'incremental_index', 0))

        url = self.get_econ_model_assignments_by_type_by_id_url(project_id, econ_model_type, model_id, filters)
        return self._delete_responses(url, data=[])
