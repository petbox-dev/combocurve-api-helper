from collections.abc import Mapping
from types import MappingProxyType
from typing import Callable, Optional, cast

from requests.structures import CaseInsensitiveDict

from ._batch import BatchChunk, BatchWriteResult
from .base import APIBase, ItemList, QueryFilters, WriteResponse

GET_LIMIT = 20_000
POST_LIMIT = 20_000
PUT_LIMIT = 20_000
PATCH_LIMIT = 20_000


# Provenance: the 400 for a body was verified live 2026-08-06 against a project monthly delete.
def _delete_filters(
    well_id: str,
    start_date: Optional[str],
    end_date: Optional[str],
) -> dict[str, str]:
    """Build the query string for a production DELETE.

    The production delete endpoints take `well`, `startDate` and `endDate` as
    **query parameters**, not as a request body -- sending them as a body returned
    `400 Bad Request` on the project monthly delete (the other three were not tried).

    `well` is REQUIRED and the dates are optional. Both published sources agree:
    the OpenAPI spec marks `well` `required: true` on all four delete routes, and
    the Postman collection describes it as `(Required) filter by well ID`. So a
    date-only delete is not a supported call -- it is refused here rather than
    sent to fail. This is also the safe reading: without a well, the date range
    would apply to every well in scope.

    `well_id` must be a string and not blank (`APIBase._is_blank`: empty or only
    whitespace) -- `''` would build `?well=` and reach the API as an ObjectId error. It
    checks the type because the 2.1.0 signature took a positional `data: ItemList`.
    An untyped caller left on the old shape passes a non-empty list, which is truthy;
    without the type check that would stringify into the query and issue a real DELETE
    against a destructive endpoint rather than failing at the call site.

    A date that is `None` is left out; a blank date raises `ValueError` rather than being
    dropped (through 3.3.1 it was dropped), because a dropped date widens the delete to
    every date of the well. Every value is sent stripped.
    """
    if not isinstance(well_id, str) or APIBase._is_blank(well_id):
        raise ValueError('well_id is required for a production delete, and must be a well id string')

    filters: dict[str, str] = {'well': well_id.strip()}
    start = APIBase._optional_nonblank_date(start_date, 'start_date')
    if start is not None:
        filters['startDate'] = start

    end = APIBase._optional_nonblank_date(end_date, 'end_date')
    if end is not None:
        filters['endDate'] = end

    return filters


# Production rows are identified by well then date.
_PRODUCTION_SORT_ORDER: Mapping[str, int] = MappingProxyType({'well': 0, 'date': 1})


class Production(APIBase):
    ######
    # URLs
    ######

    def get_company_monthly_productions_url(self, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for company monthly production.

        Builds one url. A `well` list longer than `WELL_FILTER_LIMIT` is not split here, and the
        API refuses it; `get_company_monthly_productions` splits it into batches.
        """
        url = f'{self.API_BASE_URL}/monthly-productions'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_company_daily_productions_url(self, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for company daily production.

        Builds one url. A `well` list longer than `WELL_FILTER_LIMIT` is not split here, and the
        API refuses it; `get_company_daily_productions` splits it into batches.
        """
        url = f'{self.API_BASE_URL}/daily-productions'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_project_monthly_productions_url(self, project_id: str, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for a specific project's monthly production.

        Builds one url. A `well` list longer than `WELL_FILTER_LIMIT` is not split here, and the
        API refuses it; `get_project_monthly_productions` splits it into batches.
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/monthly-productions'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_project_daily_productions_url(self, project_id: str, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for a specific project's daily production.

        Builds one url. A `well` list longer than `WELL_FILTER_LIMIT` is not split here, and the
        API refuses it; `get_project_daily_productions` splits it into batches.
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/daily-productions'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    ###########
    # API calls
    ###########

    def get_company_monthly_productions(self, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of company monthly production items.

        `filters['well']` may be a list of well ids, sent as repeated `well` keys. The API
        accepts at most 100 per request, so a longer list is split into requests of 100 wells
        and the rows are combined into one result, sorted by well then date. A comma-joined
        string is rejected by the API (400, not a valid ObjectId).

        https://docs.api.combocurve.com/api/get-monthly-productions
        """
        monthly_production = self._get_items_in_value_batches(
            self.get_company_monthly_productions_url, filters, 'well', {'take': GET_LIMIT}
        )
        return self._keysort(monthly_production, _PRODUCTION_SORT_ORDER)

    def count_company_monthly_productions(self, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of company monthly productions matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched). A `well` list
        longer than 100 is counted in batches of 100 and the counts are summed.

        https://docs.api.combocurve.com/api/head-monthly-productions
        """
        return self._count_items_in_value_batches(self.get_company_monthly_productions_url, filters, 'well')

    def post_company_monthly_productions(self, data: ItemList) -> list[WriteResponse]:
        """
        Creates monthly production items.

        https://docs.api.combocurve.com/api/post-monthly-productions
        """
        url = self.get_company_monthly_productions_url()
        monthly_production = cast('list[WriteResponse]', self._post_items(url, data))

        return monthly_production

    def put_company_monthly_productions(self, data: ItemList) -> list[WriteResponse]:
        """
        Upserts monthly production items.

        https://docs.api.combocurve.com/api/put-monthly-productions
        """
        url = self.get_company_monthly_productions_url()
        monthly_production = cast('list[WriteResponse]', self._put_items(url, data))

        return monthly_production

    def patch_company_monthly_productions(self, data: ItemList) -> list[WriteResponse]:
        """
        Updates monthly production items.

        https://docs.api.combocurve.com/api/patch-monthly-productions
        """
        url = self.get_company_monthly_productions_url()
        monthly_production = cast('list[WriteResponse]', self._patch_items(url, data))

        return monthly_production

    def delete_company_monthly_productions(
        self,
        well_id: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes company monthly production records.

        https://docs.api.combocurve.com/api/delete-monthly-productions

        Filters are query parameters; see `_delete_filters` for why, and for why
        `well_id` is required while the dates are optional.

        Returns the delete response headers, where 'X-Delete-Count' is the number
        of production records deleted.
        """
        url = self.get_company_monthly_productions_url(_delete_filters(well_id, start_date, end_date))
        return self._delete_headers(url)

    def get_company_daily_productions(self, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of company daily production items.

        `filters['well']` may be a list of well ids, sent as repeated `well` keys. The API
        accepts at most 100 per request, so a longer list is split into requests of 100 wells
        and the rows are combined into one result, sorted by well then date. A comma-joined
        string is rejected by the API (400, not a valid ObjectId).

        https://docs.api.combocurve.com/api/get-daily-productions
        """
        daily_production = self._get_items_in_value_batches(
            self.get_company_daily_productions_url, filters, 'well', {'take': GET_LIMIT}
        )
        return self._keysort(daily_production, _PRODUCTION_SORT_ORDER)

    def count_company_daily_productions(self, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of company daily productions matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched). A `well` list
        longer than 100 is counted in batches of 100 and the counts are summed.

        https://docs.api.combocurve.com/api/head-daily-productions
        """
        return self._count_items_in_value_batches(self.get_company_daily_productions_url, filters, 'well')

    def post_company_daily_productions(self, data: ItemList) -> list[WriteResponse]:
        """
        Creates daily production items.

        https://docs.api.combocurve.com/api/post-daily-productions
        """
        url = self.get_company_daily_productions_url()
        daily_production = cast('list[WriteResponse]', self._post_items(url, data))

        return daily_production

    def put_company_daily_productions(self, data: ItemList) -> list[WriteResponse]:
        """
        Upserts daily production items.

        https://docs.api.combocurve.com/api/put-daily-productions
        """
        url = self.get_company_daily_productions_url()
        daily_production = cast('list[WriteResponse]', self._put_items(url, data))

        return daily_production

    def patch_company_daily_productions(self, data: ItemList) -> list[WriteResponse]:
        """
        Updates daily production items.

        https://docs.api.combocurve.com/api/patch-daily-productions
        """
        url = self.get_company_daily_productions_url()
        daily_production = cast('list[WriteResponse]', self._patch_items(url, data))

        return daily_production

    def delete_company_daily_productions(
        self,
        well_id: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes company daily production records.

        https://docs.api.combocurve.com/api/delete-daily-productions

        Filters are query parameters; see `_delete_filters` for why, and for why
        `well_id` is required while the dates are optional.

        Returns the delete response headers, where 'X-Delete-Count' is the number
        of production records deleted.
        """
        url = self.get_company_daily_productions_url(_delete_filters(well_id, start_date, end_date))
        return self._delete_headers(url)

    # Provenance: the repeated-key list form was verified live 2026-11-20, on a project with project-scoped rows.
    # Verified live 2026-09-07, this endpoint returned zero rows for every filter on a project whose wells were all
    # company-scoped.
    def get_project_monthly_productions(self, project_id: str, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of monthly production items for a specific project id.

        `filters['well']` may be a list of well ids, sent as repeated `well` keys. The API
        accepts at most 100 per request, so a longer list is split into requests of 100 wells
        and the rows are combined into one result, sorted by well then date. A comma-joined
        string is rejected by the API (400, not a valid ObjectId).

        Note: this endpoint was seen to return zero rows for every filter on a project whose
        wells were all company-scoped -- the production lives on the company endpoint
        (`get_company_monthly_productions`), not the project one. If a project returns
        nothing here, read production from the company endpoint instead of looping per well.

        https://docs.api.combocurve.com/api/get-projects-monthly-productions
        """
        monthly_production = self._get_items_in_value_batches(
            lambda batch_filters: self.get_project_monthly_productions_url(project_id, batch_filters),
            filters,
            'well',
            {'take': GET_LIMIT},
        )
        return self._keysort(monthly_production, _PRODUCTION_SORT_ORDER)

    def count_project_monthly_productions(self, project_id: str, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of monthly productions in a project matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched). A `well` list
        longer than 100 is counted in batches of 100 and the counts are summed.

        https://docs.api.combocurve.com/api/head-projects-monthly-productions
        """
        return self._count_items_in_value_batches(
            lambda batch_filters: self.get_project_monthly_productions_url(project_id, batch_filters), filters, 'well'
        )

    def post_project_monthly_productions(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates project monthly production items.

        https://docs.api.combocurve.com/api/post-projects-monthly-productions
        """
        url = self.get_project_monthly_productions_url(project_id)
        monthly_production = cast('list[WriteResponse]', self._post_items(url, data))

        return monthly_production

    def put_project_monthly_productions(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts project monthly production items.

        https://docs.api.combocurve.com/api/put-projects-monthly-productions
        """
        url = self.get_project_monthly_productions_url(project_id)
        monthly_production = cast('list[WriteResponse]', self._put_items(url, data))

        return monthly_production

    def put_project_monthly_productions_batched(
        self,
        project_id: str,
        data: ItemList,
        *,
        chunksize: int = PUT_LIMIT,
        max_workers: int = 10,
        on_progress: Optional[Callable[[BatchChunk], None]] = None,
    ) -> BatchWriteResult:
        """Upsert project monthly production in parallel chunks, returning the 207 envelope.

        Like `put_project_monthly_productions`, but sends chunks of at most `chunksize`
        records (default `PUT_LIMIT`, the route's documented cap) concurrently and returns
        a `BatchWriteResult` instead of a flattened `ItemList`, so ``result.results[i]``
        corresponds to ``data[i]`` and per-record failures are preserved. `on_progress`
        is called once per completed chunk from the calling thread.

        A failed chunk with `may_have_applied=True` (a 5xx status, a success with no 207
        envelope or with a `results` list whose length differs from the chunk's records, or a
        connection lost or other error after the chunk was sent) is counted
        in `failed_count`, but the server may have applied it: check the server before
        sending it again.

        An empty `data`, or a `chunksize` or `max_workers` below 1, raises `ValueError` before any
        request. An `on_progress` that raises does not stop the write: every chunk is still sent, and
        `BatchProgressCallbackError` (its `result` holds the whole `BatchWriteResult`, its `__cause__` the
        callback's first exception) is raised after the last chunk.
        """
        url = self.get_project_monthly_productions_url(project_id)
        return self._request_batched(
            'put', url, data, chunksize=chunksize, max_workers=max_workers, on_progress=on_progress
        )

    def patch_project_monthly_productions(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Updates project monthly production items.

        https://docs.api.combocurve.com/api/patch-projects-monthly-productions
        """
        url = self.get_project_monthly_productions_url(project_id)
        monthly_production = cast('list[WriteResponse]', self._patch_items(url, data))

        return monthly_production

    def delete_project_monthly_productions(
        self,
        project_id: str,
        well_id: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes a project's monthly production records.

        https://docs.api.combocurve.com/api/delete-project-monthly-productions

        Filters are query parameters; see `_delete_filters` for why, and for why
        `well_id` is required while the dates are optional.

        Returns the delete response headers, where 'X-Delete-Count' is the number
        of production records deleted.
        """
        url = self.get_project_monthly_productions_url(project_id, _delete_filters(well_id, start_date, end_date))
        return self._delete_headers(url)

    # Provenance: verified live 2026-09-07, this endpoint returned zero rows for every filter on a project whose wells
    # were all company-scoped.
    def get_project_daily_productions(self, project_id: str, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of daily production items for a specific project id.

        `filters['well']` may be a list of well ids, sent as repeated `well` keys. The API
        accepts at most 100 per request, so a longer list is split into requests of 100 wells
        and the rows are combined into one result, sorted by well then date. A comma-joined
        string is rejected by the API (400, not a valid ObjectId).

        Note: this endpoint was seen to return zero rows for every filter on a project whose
        wells were all company-scoped -- the production lives on the company endpoint
        (`get_company_daily_productions`), not the project one. If a project returns nothing
        here, read production from the company endpoint instead of looping per well.

        https://docs.api.combocurve.com/api/get-projects-daily-productions
        """
        daily_production = self._get_items_in_value_batches(
            lambda batch_filters: self.get_project_daily_productions_url(project_id, batch_filters),
            filters,
            'well',
            {'take': GET_LIMIT},
        )
        return self._keysort(daily_production, _PRODUCTION_SORT_ORDER)

    def count_project_daily_productions(self, project_id: str, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of daily productions in a project matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched). A `well` list
        longer than 100 is counted in batches of 100 and the counts are summed.

        https://docs.api.combocurve.com/api/head-projects-daily-productions
        """
        return self._count_items_in_value_batches(
            lambda batch_filters: self.get_project_daily_productions_url(project_id, batch_filters), filters, 'well'
        )

    def post_project_daily_productions(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates project daily production items.

        https://docs.api.combocurve.com/api/post-projects-daily-productions
        """
        url = self.get_project_daily_productions_url(project_id)
        daily_production = cast('list[WriteResponse]', self._post_items(url, data))

        return daily_production

    def put_project_daily_productions(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Upserts project daily production items.

        https://docs.api.combocurve.com/api/put-projects-daily-productions
        """
        url = self.get_project_daily_productions_url(project_id)
        daily_production = cast('list[WriteResponse]', self._put_items(url, data))

        return daily_production

    def patch_project_daily_productions(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Updates project daily production items.

        https://docs.api.combocurve.com/api/patch-projects-daily-productions
        """
        url = self.get_project_daily_productions_url(project_id)
        daily_production = cast('list[WriteResponse]', self._patch_items(url, data))

        return daily_production

    def delete_project_daily_productions(
        self,
        project_id: str,
        well_id: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> CaseInsensitiveDict[str]:
        """
        Deletes a project's daily production records.

        https://docs.api.combocurve.com/api/delete-project-daily-productions

        Filters are query parameters; see `_delete_filters` for why, and for why
        `well_id` is required while the dates are optional.

        Returns the delete response headers, where 'X-Delete-Count' is the number
        of production records deleted.
        """
        url = self.get_project_daily_productions_url(project_id, _delete_filters(well_id, start_date, end_date))
        return self._delete_headers(url)


monthly_production_response = """
        Example response:
        [
            {
                "date": "2020-01-01",
                "choke": 123.45,
                "co2Injection": 123.45,
                "createdAt": "2020-01-01",
                "customNumber0": 123.45,
                "customNumber1": 123.45,
                "customNumber2": 123.45,
                "customNumber3": 123.45,
                "customNumber4": 123.45,
                "customNumber5": 123.45,
                "customNumber6": 123.45,
                "customNumber7": 123.45,
                "customNumber8": 123.45,
                "customNumber9": 123.45,
                "customNumber10": 123.45,
                "customNumber11": 123.45,
                "customNumber12": 123.45,
                "customNumber13": 123.45,
                "customNumber14": 123.45,
                "customNumber15": 123.45,
                "customNumber16": 123.45,
                "customNumber17": 123.45,
                "customNumber18": 123.45,
                "customNumber19": 123.45,
                "daysOn": 123.45,
                "gas": 123.45,
                "gasInjection": 123.45,
                "ngl": 123.45,
                "oil": 123.45,
                "operationalTag": "string",
                "steamInjection": 123.45,
                "updatedAt": "2020-01-01",
                "water": 123.45,
                "waterInjection": 123.45,
                "well": "string"
            }
        ]
"""

monthly_post_put_patch_response = """
        Example data:
        [
            {
                "date": "2020-01-01",
                "choke": 123.45,
                "chosenID": "string",
                "co2Injection": 123.45,
                "customNumber0": 123.45,
                "customNumber1": 123.45,
                "customNumber2": 123.45,
                "customNumber3": 123.45,
                "customNumber4": 123.45,
                "customNumber5": 123.45,
                "customNumber6": 123.45,
                "customNumber7": 123.45,
                "customNumber8": 123.45,
                "customNumber9": 123.45,
                "customNumber10": 123.45,
                "customNumber11": 123.45,
                "customNumber12": 123.45,
                "customNumber13": 123.45,
                "customNumber14": 123.45,
                "customNumber15": 123.45,
                "customNumber16": 123.45,
                "customNumber17": 123.45,
                "customNumber18": 123.45,
                "customNumber19": 123.45,
                "dataSource": "string",
                "daysOn": 123.45,
                "gas": 123.45,
                "gasInjection": 123.45,
                "ngl": 123.45,
                "oil": 123.45,
                "operationalTag": "string",
                "steamInjection": 123.45,
                "water": 123.45,
                "waterInjection": 123.45,
                "well": "string"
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
                    "well": "string",
                    "date": "2020-01-01",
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

daily_production_response = """
        Example response:
        [
            {
                "date": "2020-01-01",
                "bottomHolePressure": 123.45,
                "casingHeadPressure": 123.45,
                "choke": 123.45,
                "co2Injection": 123.45,
                "createdAt": "2020-01-01",
                "customNumber0": 123.45,
                "customNumber1": 123.45,
                "customNumber2": 123.45,
                "customNumber3": 123.45,
                "customNumber4": 123.45,
                "customNumber5": 123.45,
                "customNumber6": 123.45,
                "customNumber7": 123.45,
                "customNumber8": 123.45,
                "customNumber9": 123.45,
                "customNumber10": 123.45,
                "customNumber11": 123.45,
                "customNumber12": 123.45,
                "customNumber13": 123.45,
                "customNumber14": 123.45,
                "customNumber15": 123.45,
                "customNumber16": 123.45,
                "customNumber17": 123.45,
                "customNumber18": 123.45,
                "customNumber19": 123.45,
                "flowlinePressure": 123.45,
                "gas": 123.45,
                "gasInjection": 123.45,
                "gasLiftInjectionPressure": 123.45,
                "hoursOn": 123.45,
                "ngl": 123.45,
                "oil": 123.45,
                "operationalTag": "string",
                "steamInjection": 123.45,
                "tubingHeadPressure": 123.45,
                "updatedAt": "2020-01-01",
                "vesselSeparatorPressure": 123.45,
                "water": 123.45,
                "waterInjection": 123.45,
                "well": "string"
            }
        ]

        Example response:
        [
            {
                "date": "2020-01-01",
                "bottomHolePressure": 123.45,
                "casingHeadPressure": 123.45,
                "choke": 123.45,
                "co2Injection": 123.45,
                "createdAt": "2020-01-01",
                "customNumber0": 123.45,
                "customNumber1": 123.45,
                "customNumber2": 123.45,
                "customNumber3": 123.45,
                "customNumber4": 123.45,
                "customNumber5": 123.45,
                "customNumber6": 123.45,
                "customNumber7": 123.45,
                "customNumber8": 123.45,
                "customNumber9": 123.45,
                "customNumber10": 123.45,
                "customNumber11": 123.45,
                "customNumber12": 123.45,
                "customNumber13": 123.45,
                "customNumber14": 123.45,
                "customNumber15": 123.45,
                "customNumber16": 123.45,
                "customNumber17": 123.45,
                "customNumber18": 123.45,
                "customNumber19": 123.45,
                "flowlinePressure": 123.45,
                "gas": 123.45,
                "gasInjection": 123.45,
                "gasLiftInjectionPressure": 123.45,
                "hoursOn": 123.45,
                "ngl": 123.45,
                "oil": 123.45,
                "operationalTag": "string",
                "steamInjection": 123.45,
                "tubingHeadPressure": 123.45,
                "updatedAt": "2020-01-01",
                "vesselSeparatorPressure": 123.45,
                "water": 123.45,
                "waterInjection": 123.45,
                "well": "string"
            }
        ]
"""

daily_post_put_patch_response = """
        Example data:
        [
            {
                "date": "2020-01-01",
                "bottomHolePressure": 123.45,
                "casingHeadPressure": 123.45,
                "choke": 123.45,
                "chosenID": "string",
                "co2Injection": 123.45,
                "customNumber0": 123.45,
                "customNumber1": 123.45,
                "customNumber2": 123.45,
                "customNumber3": 123.45,
                "customNumber4": 123.45,
                "customNumber5": 123.45,
                "customNumber6": 123.45,
                "customNumber7": 123.45,
                "customNumber8": 123.45,
                "customNumber9": 123.45,
                "customNumber10": 123.45,
                "customNumber11": 123.45,
                "customNumber12": 123.45,
                "customNumber13": 123.45,
                "customNumber14": 123.45,
                "customNumber15": 123.45,
                "customNumber16": 123.45,
                "customNumber17": 123.45,
                "customNumber18": 123.45,
                "customNumber19": 123.45,
                "dataSource": "string",
                "flowlinePressure": 123.45,
                "gas": 123.45,
                "gasInjection": 123.45,
                "gasLiftInjectionPressure": 123.45,
                "hoursOn": 123.45,
                "ngl": 123.45,
                "oil": 123.45,
                "operationalTag": "string",
                "steamInjection": 123.45,
                "tubingHeadPressure": 123.45,
                "vesselSeparatorPressure": 123.45,
                "water": 123.45,
                "waterInjection": 123.45,
                "well": "string"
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
                    "well": "string",
                    "date": "2020-01-01",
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


Production.get_company_monthly_productions.__doc__ += monthly_production_response  # type: ignore [operator]
Production.get_project_monthly_productions.__doc__ += monthly_production_response  # type: ignore [operator]

Production.get_company_daily_productions.__doc__ += daily_production_response  # type: ignore [operator]
Production.get_project_daily_productions.__doc__ += daily_production_response  # type: ignore [operator]

Production.post_company_monthly_productions.__doc__ += monthly_post_put_patch_response  # type: ignore [operator]
Production.put_company_monthly_productions.__doc__ += monthly_post_put_patch_response  # type: ignore [operator]
Production.patch_company_monthly_productions.__doc__ += monthly_post_put_patch_response  # type: ignore [operator]

Production.post_company_daily_productions.__doc__ += daily_post_put_patch_response  # type: ignore [operator]
Production.put_company_daily_productions.__doc__ += daily_post_put_patch_response  # type: ignore [operator]
Production.patch_company_daily_productions.__doc__ += daily_post_put_patch_response  # type: ignore [operator]
