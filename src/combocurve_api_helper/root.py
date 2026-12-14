import warnings
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Optional, Union, cast, overload

from typing_extensions import deprecated

from .base import APIBase, Item, ItemList, QueryFilters, WriteResponse

GET_LIMIT = 200
GET_LIMIT_USERS_ROLES = 25  # the maximum `take` of `/users/roles` (400 above it; dev, 2026-12-14)


def _custom_column_argument(custom_column: Optional[str], collection: Optional[str]) -> str:
    """The project custom-columns path segment, from `custom_column` or its deprecated alias.

    2.2.2 renamed the keyword `collection` to `custom_column`, which broke keyword callers.
    `collection=` is accepted again with a `DeprecationWarning`; passing both, or neither, raises.
    """
    if collection is not None:
        if custom_column is not None:
            raise TypeError('pass custom_column or its deprecated alias collection, not both')
        warnings.warn('the collection argument is deprecated; pass custom_column', DeprecationWarning, stacklevel=3)
        return collection
    if custom_column is None:
        raise TypeError("missing required argument: 'custom_column'")
    return custom_column


_USERS_ROLES_NUMBER_FILTERS = ('skip', 'take')


def _checked_users_roles_filters(filters: Optional[QueryFilters]) -> Optional[QueryFilters]:
    """`filters` of `get_users_roles` with each value checked, or `ValueError` naming the key before any request.
    `None` leaves its key out. A blank value (empty, only whitespace, or a list that is empty or holds a blank
    element) can be read as no filter, which would return every user. A value must be a `str` or a sequence of
    `str`; `skip` and `take` may be a whole number (`APIBase._require_whole_number`, sent as its `int`). Any other
    value (a float, bytes, a set, a list holding a number) raised `TypeError` from the blank check or was sent as
    its `str()`."""
    if filters is None:
        return None
    checked: dict[str, Union[str, int, Sequence[str], None]] = {}
    for key, value in filters.items():
        argument = f'filters[{key!r}]'
        if value is None:
            continue
        if APIBase._is_blank(value):
            raise ValueError(f'{argument} is blank; pass a value or leave the key out')
        if isinstance(value, str):
            checked[key] = value
        elif key in _USERS_ROLES_NUMBER_FILTERS and APIBase._as_integer(value) is not None:
            checked[key] = APIBase._require_whole_number(value, argument, 0)
        elif isinstance(value, Sequence) and all(isinstance(element, str) for element in value):
            if any(APIBase._is_blank(element) for element in value):
                raise ValueError(f'{argument} is blank; pass a value or leave the key out')
            checked[key] = list(value)
        else:
            raise ValueError(f'{argument} must be a str or a sequence of str, not {type(value).__name__} {value!r}')
    return checked


# The root volume routes reject any request that does not scope itself to one of these.
# Enforced locally so the mistake is a ValueError at the call site rather than a round
# trip that always 400s. `well` is not a scope on its own: see `_require_volume_scope`.
_VOLUME_SCOPE_FILTERS = ('project', 'forecast')


# Provenance: the `well` filter rules were verified live 2026-11-20.
def _require_volume_scope(filters: Optional[QueryFilters]) -> QueryFilters:
    """Return `filters` unchanged, or raise if it does not scope the volume query.

    The scope is `project` or `forecast`. A `well` filter also needs `forecast`: the API returns 400
    for `well` alone and for `project` with `well`, and accepts `well` with `forecast`. The list methods
    do not call this for the `project` scope without `forecast`; with `well` they read it one forecast at
    a time, so there `well` with `project` is accepted.
    """
    if filters and filters.get('well') and not filters.get('forecast'):
        raise ValueError(
            "a 'well' filter on the root volume routes must come with 'forecast'; the API rejects "
            "'well' alone and 'well' with 'project' (the get_root_forecast_*_volumes list methods also take "
            "'well' with 'project', read one forecast at a time)"
        )

    if not filters or not any(filters.get(key) for key in _VOLUME_SCOPE_FILTERS):
        raise ValueError(
            "filters must include at least one of 'project' or 'forecast' ('well' only together with "
            "'forecast'); the API rejects an unscoped forecast-volumes request"
        )

    return filters


# The filters that leave a project-scoped read's rows comparable with the project count: `project` itself,
# `forecast` when it is empty (no forecast scope) and `take`, which sets the page size, not the rows returned.
# A `skip` of 0 is comparable too. Any other filter with a value (`well`, `startDate`, `endDate`, a `skip`
# above 0, `cursor`, ...) skips the count check.
_COUNT_COMPARABLE_VOLUME_FILTERS = frozenset({'project', 'forecast', 'take'})


def _narrows_the_project_rows(filters: QueryFilters) -> bool:
    """True when a filter of `filters` narrows a project-scoped volume read below the whole project, so the
    project count does not apply to its rows."""
    for key, value in filters.items():
        if value is None or key in _COUNT_COMPARABLE_VOLUME_FILTERS:
            continue
        if key == 'skip' and str(value).strip() == '0':
            continue
        return True
    return False


def _check_project_volume_rows(rows: ItemList, project_id: str, expected_count: Optional[int], read_name: str) -> None:
    """Raise `RuntimeError` when `rows` of project `project_id` hold a (forecast, well) pair twice, or, when
    `expected_count` is given, when their total differs from it. Before ComboCurve 48.1 the server's project
    listing repeated some pairs and dropped as many others at a total equal to the count, so the total alone
    proves nothing: the listing is one row per (forecast, well), and a repeated pair is the defect."""
    seen_pairs: set[tuple[object, object]] = set()
    for row in rows:
        pair = (row.get('forecast'), row.get('well'))
        if pair in seen_pairs:
            raise RuntimeError(
                f'the {read_name} of project {project_id} repeats the (forecast, well) pair {pair}: the rows are '
                'repeated (or the project changed during the read)'
            )
        seen_pairs.add(pair)

    if expected_count is not None and len(rows) != expected_count:
        raise RuntimeError(
            f'the {read_name} of project {project_id} returned {len(rows)} volume rows, but the project count is '
            f'{expected_count}: the rows are incomplete or repeated (or the project changed during the read)'
        )


def _project_only_scope(filters: Optional[QueryFilters]) -> Optional[str]:
    """The project id when `filters` scopes a root volume listing to `project` and not to `forecast` (the
    scope whose listing the getters read checked, see `_get_project_root_volumes_checked`); None for any
    other scope. A `project` that is not one id string is refused."""
    if not filters or not filters.get('project') or filters.get('forecast'):
        return None
    project_id = filters['project']
    if not isinstance(project_id, str):
        raise ValueError(f"filters['project'] must be one project id string, not {project_id!r}")
    return project_id


class Root(APIBase):
    if TYPE_CHECKING:
        # Provided at runtime by `Forecasts`: the project-scoped root volume reads list the project's
        # forecasts, so `Root` works only composed with `Forecasts` (as in `ComboCurveAPI`). Declared here
        # for the type checker only, with the same signature; mypy checks it against `Forecasts` there.
        def get_forecasts(self, project_id: str, filters: Optional[dict[str, str]] = None) -> ItemList: ...

    ######
    # URLs
    ######

    def get_custom_columns_url(self, collection: str, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url for custom columns.
        """
        url = f'{self.API_BASE_URL}/custom-columns/{collection}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_well_identifiers_url(self) -> str:
        """
        Returns the API url for well identifiers.
        """
        # `wells-identifiers`, plural `wells` -- the route is spelled that way in both
        # the Postman collection and the OpenAPI spec (`operationId: patch-wells-identifiers`,
        # which is also this method's docs slug). The singular `well-identifiers` shipped
        # here through 2.1.0 and 404s.
        return f'{self.API_BASE_URL}/wells-identifiers'

    def get_tags_url(self, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url for tags.
        """
        url = f'{self.API_BASE_URL}/tags'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_root_econ_runs_url(self, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url for econ runs.
        """
        url = f'{self.API_BASE_URL}/econ-runs'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_root_econ_run_by_id_url(self, econrun_id: str) -> str:
        """
        Returns the API url for a specific econ run from its econ run id.
        """
        return f'{self.API_BASE_URL}/econ-runs/{econrun_id}'

    def get_root_forecast_daily_volumes_url(self, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for daily volumes.
        """
        # The ROOT volume routes are flat and hyphenated -- `forecast-daily-volumes`, not
        # `forecasts/daily-volumes`. Only the project-scoped pair nests under `forecasts/`
        # (`projects/{id}/forecasts/{id}/daily-volumes`, see forecasts.py). The nested
        # spelling shipped here through 2.1.0 and 404s ("Method does not exist").
        url = f'{self.API_BASE_URL}/forecast-daily-volumes'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_root_forecast_monthly_volumes_url(self, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for monthly volumes.
        """
        # Flat and hyphenated, as with the daily route above.
        url = f'{self.API_BASE_URL}/forecast-monthly-volumes'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_users_roles_url(self, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url for company users and their roles, with `filters` as its query string.
        """
        return f'{self.API_BASE_URL}/users/roles' + self._build_params_string(filters)

    @overload
    def get_project_custom_columns_url(
        self, project_id: str, custom_column: str, filters: Optional[dict[str, str]] = None
    ) -> str: ...

    @overload
    @deprecated('the collection argument is deprecated; pass custom_column')
    def get_project_custom_columns_url(
        self,
        project_id: str,
        custom_column: None = None,
        filters: Optional[dict[str, str]] = None,
        *,
        collection: str,
    ) -> str: ...

    def get_project_custom_columns_url(
        self,
        project_id: str,
        custom_column: Optional[str] = None,
        filters: Optional[dict[str, str]] = None,
        *,
        collection: Optional[str] = None,
    ) -> str:
        """
        Returns the API url for a project's custom columns. `custom_column` -- "Currently
        only `headers` is supported" per the docs. `custom_column` is required; `collection`
        is its deprecated keyword alias (the name before 2.2.2).

        The overloads make a type checker refuse a call with neither argument, and flag a
        `collection=` call as deprecated. At run time a call with neither, or with both, raises
        `TypeError` before the url is built, and `collection=` warns with `DeprecationWarning`.
        """
        segment = _custom_column_argument(custom_column, collection)
        url = f'{self.API_BASE_URL}/projects/{project_id}/custom-columns/{segment}'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    ###########
    # API calls
    ###########

    def get_custom_columns(self, collection: str, filters: Optional[dict[str, str]] = None) -> Item:
        """
        Returns a list of custom columns. See other convenience methods for specific collections.

        https://docs.api.combocurve.com/api/get-custom-columns
        """
        url = self.get_custom_columns_url(collection, filters)
        columns = self._get_items(url)
        return columns[0]

    def get_custom_columns_wells(self, filters: Optional[dict[str, str]] = None) -> Item:
        """
        Returns a list of custom columns for Wells.

        https://docs.api.combocurve.com/api/get-custom-columns
        """
        return self.get_custom_columns('wells', filters)

    def get_custom_columns_daily_production(self, filters: Optional[dict[str, str]] = None) -> Item:
        """
        Returns a list of custom columns for Daily Production.

        https://docs.api.combocurve.com/api/get-custom-columns
        """
        return self.get_custom_columns('daily-productions', filters)

    def get_custom_columns_monthly_production(self, filters: Optional[dict[str, str]] = None) -> Item:
        """
        Returns a list of custom columns for Monthly Production.

        https://docs.api.combocurve.com/api/get-custom-columns
        """
        return self.get_custom_columns('monthly-productions', filters)

    def patch_well_identifiers(self, data: ItemList) -> list[WriteResponse]:
        """
        Update well identifiers.

        https://docs.api.combocurve.com/api/patch-wells-identifiers

        Structure of data:
        [
            ...,
            {
                "wellId": "5e272d39b78210dd2a1bd8fe", // required
                        "newInfo": { // at least one of them.
                            "chosenKeyID": "api14",
                            "companyScope": true,
                            "dataSource": "internal"
                        }
            },
            ...
        ]
        """
        url = self.get_well_identifiers_url()
        return cast('list[WriteResponse]', self._patch_items(url, data))

    def get_tags(self, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of tags.

        https://docs.api.combocurve.com/api/get-tags

        Example response:
        [
            {
                "createdAt": "2020-01-01",
                "description": "string",
                "name": "Example",
                "updatedAt": "2020-01-01"
            }
        ]
        """
        url = self.get_tags_url(filters)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)

    def count_tags(self, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of tags matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-tags
        """
        return self._count_items(self.get_tags_url(filters))

    def get_root_econ_runs(self, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of econ runs.

        https://docs.api.combocurve.com/api/get-root-econ-runs
        """
        url = self.get_root_econ_runs_url(filters)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)

    def count_root_econ_runs(self, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of econ runs across the company matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-root-econ-runs
        """
        return self._count_items(self.get_root_econ_runs_url(filters))

    def get_root_econ_run_by_id(self, id: str) -> Item:
        """
        Returns a specific econ run from its econ run id.

        https://docs.api.combocurve.com/api/get-root-econ-run-by-id
        """
        url = self.get_root_econ_run_by_id_url(id)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)[0]

    def _get_root_forecast_volumes(
        self,
        build_url: Callable[[Optional[QueryFilters]], str],
        count: Callable[[Optional[QueryFilters]], int],
        filters: Optional[QueryFilters],
    ) -> ItemList:
        """The rows of a root volume listing (`build_url` is the daily or monthly url builder, `count` its count
        method). A `forecast` scope is read as sent. A `project` scope without `forecast` is read as one project
        listing and checked (see the public getters), or, with `well`, which the server refuses with `project`,
        one forecast at a time."""
        project_id = _project_only_scope(filters)
        if project_id is None or filters is None:
            return self._get_items_in_value_batches(
                build_url, _require_volume_scope(filters), 'well', {'take': GET_LIMIT}
            )
        # `is not None`, not truthiness: an empty `well` list must reach the per-forecast read, which refuses it;
        # the project listing would drop it from the query and read the whole project.
        if filters.get('well') is not None:
            return self._get_project_root_volumes_per_forecast(build_url, project_id, filters)
        return self._get_project_root_volumes_checked(build_url, count, project_id, filters)

    def _get_project_root_volumes_checked(
        self,
        build_url: Callable[[Optional[QueryFilters]], str],
        count: Callable[[Optional[QueryFilters]], int],
        project_id: str,
        filters: QueryFilters,
    ) -> ItemList:
        """The rows of project `project_id`'s root volume listing, read as the server's project listing and
        checked: no repeated (forecast, well) pair, and, when no filter narrows the read, a row total equal to
        the project count. Before ComboCurve 48.1 that listing repeated and dropped rows while its count stayed
        right; the check makes a return of that defect raise instead of returning wrong rows."""
        if filters.get('cursor') is not None:
            raise ValueError(
                "'cursor' cannot be combined with a project-scoped root volume read: the collection documents no "
                "'cursor' for these routes. Pass 'skip' to page, or 'forecast' to read one forecast."
            )
        expected_count = None if _narrows_the_project_rows(filters) else count({'project': project_id})
        # An empty `forecast` (this scope has none) is not sent: the route could read `forecast=` as a filter.
        listing_filters = {key: value for key, value in filters.items() if key != 'forecast'}
        rows = self._get_items(build_url(listing_filters), {'take': GET_LIMIT})
        _check_project_volume_rows(rows, project_id, expected_count, 'listing')
        return rows

    # Provenance: the 400 for `well` with `project` was observed on 2026-12-08.
    def _get_project_root_volumes_per_forecast(
        self,
        build_url: Callable[[Optional[QueryFilters]], str],
        project_id: str,
        filters: QueryFilters,
    ) -> ItemList:
        """The rows of project `project_id`'s root volume listing for a `well` filter, read one forecast at a
        time (`filters` without `project`, plus each forecast), because the server refuses `well` with
        `project` (400 "a single `forecast` filter must also be used"). Checked for a repeated
        (forecast, well) pair. Paging filters are refused: every forecast request would apply them on its
        own."""
        self._filter_value_batches(filters, 'well')  # refuses an empty `well` list before any request
        paging_keys = self._paging_filters_in(filters)
        if paging_keys:
            raise ValueError(
                f'{paging_keys[0]!r} cannot be combined with a project-scoped root volume read: it is read one '
                f'forecast at a time, and every forecast request would apply {paging_keys[0]!r} on its own. '
                f"Pass 'forecast' to page through one forecast."
            )

        filters_without_project = {key: value for key, value in filters.items() if key != 'project'}
        wells = filters_without_project.get('well')
        if isinstance(wells, Sequence) and not isinstance(wells, str):
            # A well named twice would read its rows twice, which the repeated-pair check below reads as the
            # server defect; `_filter_value_batches` de-duplicates only a list it splits. Stripped first, as
            # every request sends the ids, so `' a '` and `'a'` are one well.
            filters_without_project['well'] = list(dict.fromkeys(self._as_text(well).strip() for well in wells))
        rows: ItemList = []
        for forecast in self.get_forecasts(project_id):
            forecast_filters = {**filters_without_project, 'forecast': str(forecast['id'])}
            rows.extend(self._get_items_in_value_batches(build_url, forecast_filters, 'well', {'take': GET_LIMIT}))

        # `well` narrows the rows, so the project count does not apply: only the repeated-pair check runs.
        _check_project_volume_rows(rows, project_id, None, 'per-forecast read')
        return rows

    # Provenance: the 400 `Unrecognized filter` for `sort` was observed on 2026-11-21. The 400 for `well` alone and for
    # `project` with `well` was verified live 2026-11-20. The wrong rows of the project listing before 48.1 were
    # observed on 2026-11-21. Since 48.1 it is exact (2026-12-08: projects of 216 to 24,798 monthly rows and 216 to
    # 3,983 daily rows, no pair repeated or missing). The 400 "a single `forecast` filter must also be used" for
    # `project` with `well` was observed on 2026-12-08.
    def get_root_forecast_daily_volumes(self, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of daily volumes, one row per (forecast, well); each row's `forecast` field
        names its forecast.

        Scope: `filters` is REQUIRED here, unlike the other root list methods, and must carry `project`
        or `forecast`. The API rejects any other request with a ValidationError, so it is refused
        locally rather than sent. Accepted keys are `project`, `forecast`, `well`, `startDate`,
        `endDate`, `skip` and `take`; `sort` is not accepted (400 `Unrecognized filter`).

        `filters['well']` is accepted with `forecast`, and with `project` (read per forecast, below); the API
        returns 400 for `well` alone and for `project` with `well`, so `well` alone is refused locally. It may
        be a list of well ids, sent as repeated `well` keys. The API accepts at most 100 per request, so a
        longer list is split into requests of 100 wells and the volumes are combined into one list.

        `project` without `forecast` is read as the server's project listing, and checked. Until ComboCurve
        48.1 that listing returned wrong rows above one page of 200 while its count stayed right (repeated and
        missing (forecast, well) pairs, or an early stop on a short page), and 3.3.0 and 3.3.1 read the
        project one forecast at a time instead. Since 48.1 it was exact on the projects read (216 to 24,798
        monthly rows, 216 to 3,983 daily rows). The check stays: one
        HEAD `count_root_forecast_daily_volumes({'project': P})`, then `RuntimeError` when the row total differs
        from it or a (forecast, well) pair is read twice (the old defect repeated and dropped pairs at an equal
        total). The count is not sent, and the total not checked, when any filter other than `project`, `take`
        and a `skip` of 0 has a value (`startDate`, `endDate`, `skip`). A `cursor` is refused with `ValueError`:
        the collection documents no `cursor` for these routes.

        `project` with `well` is read one forecast at a time, because the server refuses that pair (400 "a
        single `forecast` filter must also be used"): the project's forecasts come from
        `Forecasts.get_forecasts(P)`, and each listing carries the caller's filters with `project` replaced by
        `forecast`. Those rows come grouped by forecast, in `get_forecasts` order. A repeated pair raises
        `RuntimeError`; `skip` (other than 0) and `cursor` are refused with `ValueError`, because each forecast
        request would apply them on its own.

        https://docs.api.combocurve.com/api/get-root-forecast-daily-volumes

        Example response:
        [
            {
                "project": "string",
                "forecast": "string",
                "forecastType": "deterministic",
                "well": "string",
                "resolution": "monthly",
                "phases": [
                    {
                        "phase": "customNumber5",
                        "series": [
                            {
                                "eur": 123.45,
                                "series": "best",
                                "startDate": "2020-01-01",
                                "endDate": "2020-01-01",
                                "volumes": [
                                    123.45
                                ]
                            }
                        ],
                        "forecastOutputId": "5e272d38b78910dd2a1bd691",
                        "ratio": {
                            "eur": 123.45,
                            "basePhase": "oil",
                            "startDate": "2020-01-01",
                            "endDate": "2020-01-01",
                            "volumes": [
                                123.45
                            ]
                        }
                    }
                ]
            }
        ]
        """
        return self._get_root_forecast_volumes(
            self.get_root_forecast_daily_volumes_url, self.count_root_forecast_daily_volumes, filters
        )

    # Provenance: the project count equalled the sum of the per-forecast counts on every project examined (one tenant),
    # 2026-11-21.
    def count_root_forecast_daily_volumes(self, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of forecast daily-volume documents matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched). `filters` must carry
        `project` or `forecast`, as for `get_root_forecast_daily_volumes`; `well` only together with
        `forecast`. A `well` list longer than 100 is counted in batches of 100 and the counts are summed.
        For the count of one forecast by its path, use `Forecasts.count_forecast_daily_volumes`.

        With `project` alone the count matched the sum of the per-forecast counts on every project examined, where
        the listing defect described in `get_root_forecast_daily_volumes` did not reach it; that method sends this
        count to check its project read.

        https://docs.api.combocurve.com/api/head-root-forecast-daily-volumes
        """
        return self._count_items_in_value_batches(
            self.get_root_forecast_daily_volumes_url, _require_volume_scope(filters), 'well'
        )

    # Provenance: the 400 `Unrecognized filter` for `sort` was observed on 2026-11-21. The 400 for `well` alone and for
    # `project` with `well` was verified live 2026-11-20.
    def get_root_forecast_monthly_volumes(self, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of monthly volumes, one row per (forecast, well); each row's `forecast` field
        names its forecast.

        Scope: `filters` is REQUIRED here, unlike the other root list methods, and must carry `project`
        or `forecast`. The API rejects any other request with a ValidationError, so it is refused
        locally rather than sent. Accepted keys are `project`, `forecast`, `well`, `startDate`,
        `endDate`, `skip` and `take`; `sort` is not accepted (400 `Unrecognized filter`).

        `filters['well']` is accepted with `forecast`, and with `project` (read per forecast, below); the API
        returns 400 for `well` alone and for `project` with `well`, so `well` alone is refused locally. It may
        be a list of well ids, sent as repeated `well` keys. The API accepts at most 100 per request, so a
        longer list is split into requests of 100 wells and the volumes are combined into one list.

        `project` without `forecast` is read as the server's project listing, and checked, exactly as in
        `get_root_forecast_daily_volumes` (with `count_root_forecast_monthly_volumes` as the count); `project`
        with `well` is read one forecast at a time, as there.

        https://docs.api.combocurve.com/api/get-root-forecast-monthly-volumes

        Example response:
        [
            {
                "project": "string",
                "forecast": "string",
                "forecastType": "deterministic",
                "well": "string",
                "resolution": "monthly",
                "phases": [
                    {
                        "phase": "customNumber5",
                        "series": [
                            {
                                "eur": 123.45,
                                "series": "best",
                                "startDate": "2020-01-01",
                                "endDate": "2020-01-01",
                                "volumes": [
                                    123.45
                                ]
                            }
                        ],
                        "forecastOutputId": "5e272d38b78910dd2a1bd691",
                        "ratio": {
                            "eur": 123.45,
                            "basePhase": "oil",
                            "startDate": "2020-01-01",
                            "endDate": "2020-01-01",
                            "volumes": [
                                123.45
                            ]
                        }
                    }
                ]
            }
        ]
        """
        return self._get_root_forecast_volumes(
            self.get_root_forecast_monthly_volumes_url, self.count_root_forecast_monthly_volumes, filters
        )

    # Provenance: the project count equalled the sum of the per-forecast counts on every project examined (one tenant),
    # 2026-11-21.
    def count_root_forecast_monthly_volumes(self, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of forecast monthly-volume documents matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched). `filters` must carry
        `project` or `forecast`, as for `get_root_forecast_monthly_volumes`; `well` only together with
        `forecast`. A `well` list longer than 100 is counted in batches of 100 and the counts are summed.
        For the count of one forecast by its path, use `Forecasts.count_forecast_monthly_volumes`.

        With `project` alone the count matched the sum of the per-forecast counts on every project examined, where
        the listing defect described in `get_root_forecast_monthly_volumes` did not reach it; that method sends this
        count to check its project read.

        https://docs.api.combocurve.com/api/head-root-forecast-monthly-volumes
        """
        return self._count_items_in_value_batches(
            self.get_root_forecast_monthly_volumes_url, _require_volume_scope(filters), 'well'
        )

    # Provenance: dev, 2026-12-14 (read-only GETs): `take=25` answered 200, `take=26` and `take=200` (this method's
    # page size until then, so every call failed) 400 "`26` is out of the valid range. Must be between 1 and 25".
    # Each of `userId`, `email` and `project` (values from the first record) narrowed the list to one user;
    # `role=Project Administrator` to three; a `userId` or `project` that matches nothing, or an unknown `role`
    # label, answered 200 with an empty list.
    def get_users_roles(self, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns a list of company users and their roles, in pages of 25 (the route's maximum; it answers a larger
        `take` with 400).

        `filters` take the query keys the route documents: `userId`, `email`, `project` (a project id) and `role`
        (a role label such as `Project Administrator`, as `roles` reads), plus `sort`, `skip` and `take`. A
        `userId` or `project` that matches nothing, and an unknown `role` label, answered with an empty list when
        probed; no other filter was tried with a value that matches nothing. A value of `None` leaves its key
        out; a blank value (empty, only whitespace, or a list that is empty or holds a blank element) is refused
        with `ValueError` before any request, because the route could read it as no filter and return every user.
        A value must be a `str`, a sequence of `str` (sent as repeated keys), or, for `skip` and `take`, a whole
        number; any other value (a float, bytes, a set, a list holding a number) is refused with `ValueError`.

        https://docs.api.combocurve.com/api/get-users-roles

        Example response:
        [
            {
                "userId": "5e272d38b78910dd2a1bd691",
                "firstName": "string",
                "lastName": "string",
                "email": "string",
                "resourceRoles": [
                    {
                        "resourceId": "5e272d38b78910dd2a1bd691",
                        "resourceType": "string",
                        "roles": [
                            "string"
                        ]
                    }
                ]
            }
        ]
        """
        url = self.get_users_roles_url(_checked_users_roles_filters(filters))
        params = {'take': GET_LIMIT_USERS_ROLES}
        return self._get_items(url, params)

    @overload
    def get_project_custom_columns(
        self, project_id: str, custom_column: str, filters: Optional[dict[str, str]] = None
    ) -> ItemList: ...

    @overload
    @deprecated('the collection argument is deprecated; pass custom_column')
    def get_project_custom_columns(
        self,
        project_id: str,
        custom_column: None = None,
        filters: Optional[dict[str, str]] = None,
        *,
        collection: str,
    ) -> ItemList: ...

    # Provenance: verified live: a project with no custom headers returns `[]`; a project with several returns one dict
    # per header.
    def get_project_custom_columns(
        self,
        project_id: str,
        custom_column: Optional[str] = None,
        filters: Optional[dict[str, str]] = None,
        *,
        collection: Optional[str] = None,
    ) -> ItemList:
        """
        Returns a project's custom well-header definitions. `custom_column` is
        "Currently only `headers` is supported" per the docs -- unlike the sibling
        `get_custom_columns`, whose `collection` argument is a collection name
        ('wells', 'daily-productions', ...), this one is not. The project-scoped
        counterpart to `get_custom_columns`. `custom_column` is required; `collection`
        is its deprecated keyword alias (the name before 2.2.2) and warns.

        The overloads make a type checker refuse a call with neither argument, and flag a
        `collection=` call as deprecated. At run time a call with neither, or with both, raises
        `TypeError` before anything is sent, and `collection=` warns with `DeprecationWarning`.

        The response is a list with one entry per project custom header: `[]` if the
        project has none defined, or one dict per header for a project with several.

        https://docs.api.combocurve.com/api/get-project-custom-columns

        Example response:
        [
            {
                "headerName": "string",
                "headerType": "string",
                "headerLabel": "string"
            }
        ]
        """
        segment = _custom_column_argument(custom_column, collection)
        url = self.get_project_custom_columns_url(project_id, segment, filters)
        return self._get_items(url)
