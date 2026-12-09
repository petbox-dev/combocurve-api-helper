from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Optional, cast

from .base import APIBase, Item, ItemList

GET_LIMIT = 200
GET_LIMIT_MONTHLY_EXPORTS = 100
CONCURRENCY_MONTHLY_EXPORTS = 10


def flatten_outputs(result: Item) -> Optional[Item]:
    if 'output' not in result:
        return None

    output = result.pop('output')

    # this happens is a well has no economic output, i.e. no forecast or
    # ownership model. In this case some basic header information exists,
    # but the 'output' key is None. We return only the header data.
    if output is None:
        return {**result}

    if not isinstance(output, dict):
        raise TypeError(f'Expected output to be a dict, got {type(output)}')

    out = {k: v for k, v in output.items()}
    return {**result, **out}


# Newest run first: runDate leads, and callers pass reverse=True.
_ECON_RUN_SORT_ORDER: Mapping[str, int] = MappingProxyType({'runDate': 0, 'status': 1, 'id': 2})


class EconRuns(APIBase):
    ######
    # URLs
    ######

    def get_econ_runs_url(self, project_id: str, scenario_id: str, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url of econ runs for a specific project id and
        scenario id.
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/scenarios/{scenario_id}/econ-runs'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_econ_run_by_id_url(self, project_id: str, scenario_id: str, econ_run_id: str) -> str:
        """
        Returns the API url for a specific econ run from its econ run id.
        """
        base_url = self.get_econ_runs_url(project_id, scenario_id)
        return f'{base_url}/{econ_run_id}'

    def get_econ_run_onelines_url(
        self, project_id: str, scenario_id: str, econ_run_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url for onelines for a specific project id, scenario id,
        and econ run id.
        """
        base_url = self.get_econ_run_by_id_url(project_id, scenario_id, econ_run_id)
        url = f'{base_url}/one-liners'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_econ_run_combo_names_url(self, project_id: str, scenario_id: str, econ_run_id: str) -> str:
        """
        Returns the API url for onelines for a specific project id, scenario id,
        and econ run id.
        """
        base_url = self.get_econ_run_onelines_url(project_id, scenario_id, econ_run_id)
        return f'{base_url}/combo-names'

    def get_econ_run_monthly_export_id_url(
        self, project_id: str, scenario_id: str, econ_run_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url for monthly exports for a specific project id,
        scenario id, and econ run id.
        """
        base_url = self.get_econ_run_by_id_url(project_id, scenario_id, econ_run_id)
        url = f'{base_url}/monthly-exports'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_econ_run_monthly_export_url(
        self, project_id: str, scenario_id: str, econ_run_id: str, monthly_export_id: str
    ) -> str:
        """
        Returns the API url for monthly exports for a specific project id,
        scenario id, econ run id,
        and monthly export id.
        """
        base_url = self.get_econ_run_monthly_export_id_url(project_id, scenario_id, econ_run_id)
        return f'{base_url}/{monthly_export_id}'

    def get_econ_run_oneline_by_id_url(
        self, project_id: str, scenario_id: str, econ_run_id: str, oneline_id: str
    ) -> str:
        """
        Returns the API url for a specific oneline from its oneline id.
        """
        base_url = self.get_econ_run_onelines_url(project_id, scenario_id, econ_run_id)
        return f'{base_url}/{oneline_id}'

    def get_econ_run_monthly_econ_result_by_id_url(
        self, project_id: str, scenario_id: str, econ_run_id: str, filters: Optional[dict[str, str]] = None
    ) -> str:
        """
        Returns the API url for monthly econ results for a specific project id,
        scenario id, and econ run id.
        """
        base_url = self.get_econ_run_by_id_url(project_id, scenario_id, econ_run_id)
        url = f'{base_url}/monthly-econ-results'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    ###########
    # API calls
    ###########

    def get_econ_runs(
        self,
        project_id: str,
        scenario_id: str,
        add_combo_names: bool = True,
        filters: Optional[dict[str, str]] = None,
    ) -> ItemList:
        """
        Returns a list of econ runs for a specific project id and scenario id, newest `runDate`
        first. Pages of 200 are requested.

        `add_combo_names` will add the list of combo names to each econ run (one more request per
        run).

        `filters` take the query keys the route documents: `runDate` and `tags` (the same keys as
        `count_econ_runs`, so a filtered count has a matching list), plus `sort`, `skip` and `take`.
        The runs are re-sorted here, newest first, so `sort` does not change the order returned. A
        `take` in `filters` replaces the page size of 200.

        https://docs.api.combocurve.com/api/get-econ-runs

        Example response:
        [
            {
                "id": "5e272d38b78910dd2a1bd691",
                "project": "string",
                "runDate": "2020-01-01",
                "scenario": "string",
                "status": "string",
                "tags": [
                    {
                        "name": "Example",
                        "description": "string"
                    }
                ],
                "outputParams": {
                    "prodAnalyticsType": "none"
                }
            }
        ]
        """
        url = self.get_econ_runs_url(project_id, scenario_id, filters)
        params = {'take': GET_LIMIT}
        econruns = self._get_items(url, params)

        if add_combo_names:
            self.update_econ_run_combo_names(econruns, project_id, scenario_id)

        return self._keysort(econruns, _ECON_RUN_SORT_ORDER, reverse=True)

    def count_econ_runs(self, project_id: str, scenario_id: str, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of econ runs in a scenario matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-econ-runs
        """
        return self._count_items(self.get_econ_runs_url(project_id, scenario_id, filters))

    def get_econ_run_by_id(
        self, project_id: str, scenario_id: str, econ_run_id: str, add_combo_names: bool = True
    ) -> Item:
        """
        Returns a specific econ run from its econ run id.

        `add_combo_names` will add the list of combo names to the econ run.
        """
        url = self.get_econ_run_by_id_url(project_id, scenario_id, econ_run_id)
        econruns = self._get_items(url)

        if add_combo_names:
            self.update_econ_run_combo_names(econruns, project_id, scenario_id)

        return self._keysort(econruns, _ECON_RUN_SORT_ORDER, reverse=True)[0]

    def get_econ_run_combo_names(self, project_id: str, scenario_id: str, econ_run_id: str) -> list[str]:
        """
        Returns a list of combo names for a specific project id, scenario id,
        and econ run id.
        """
        url = self.get_econ_run_combo_names_url(project_id, scenario_id, econ_run_id)
        params = {'take': GET_LIMIT}
        data = self._get_items(url, params)

        return cast('list[str]', sorted(set(data)))

    def get_econ_run_onelines(
        self, project_id: str, scenario_id: str, econ_run_id: str, filters: Optional[dict[str, str]] = None
    ) -> ItemList:
        """
        Returns a list of onelines for a specific project id, scenario id, and econ run id, in the
        order received. Each one-liner's `output` object is merged into the one-liner itself. Pages
        of 200 are requested.

        `filters` take the query keys the route documents: `comboName` and `well` (the same keys as
        `count_econ_run_onelines`, so a filtered count has a matching list), plus `sort`, `skip` and
        `take`. A `take` in `filters` replaces the page size of 200.

        https://docs.api.combocurve.com/api/get-one-liners

        The example response is large; see it on the docs page linked above.
        """
        url = self.get_econ_run_onelines_url(project_id, scenario_id, econ_run_id, filters)

        # in this specific case we do some post-processing to "flatten" the results
        # into the expected type of: ItemList
        params = {'take': GET_LIMIT}
        items = self._get_items(url, params)

        onelines = [
            item
            for item in (flatten_outputs(item) for item in items)
            # if item is not None
        ]

        return onelines  # type: ignore[return-value]

    def count_econ_run_onelines(
        self, project_id: str, scenario_id: str, econ_run_id: str, filters: Optional[dict[str, str]] = None
    ) -> int:
        """
        Returns the number of one-liners of an econ run matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-one-liners
        """
        return self._count_items(self.get_econ_run_onelines_url(project_id, scenario_id, econ_run_id, filters))

    def count_econ_run_monthly_exports(
        self, project_id: str, scenario_id: str, econ_run_id: str, filters: Optional[dict[str, str]] = None
    ) -> int:
        """
        Returns the number of econ monthly documents of an econ run matching `filters` (the
        collection's description of this HEAD route), from the `X-Query-Count` header of a HEAD
        request (no documents are fetched). Creates no export, unlike `post_econ_run_monthly_export`
        on the same path.

        https://docs.api.combocurve.com/api/head-monthly-exports
        """
        return self._count_items(self.get_econ_run_monthly_export_id_url(project_id, scenario_id, econ_run_id, filters))

    def get_econ_run_oneline_by_id(self, project_id: str, scenario_id: str, econ_run_id: str, oneline_id: str) -> Item:
        """
        Returns a specific oneline from its project id, scenario id, econ run id,
        and oneline id.

        https://docs.api.combocurve.com/api/get-one-liner-by-id

        The example response is large; see it on the docs page linked above.
        """
        url = self.get_econ_run_oneline_by_id_url(project_id, scenario_id, econ_run_id, oneline_id)
        items = self._get_items(url)

        return cast('Item', flatten_outputs(items[0]))

    def get_econ_run_monthly_econ_result_by_id(
        self, project_id: str, scenario_id: str, econ_run_id: str, columns: list[str]
    ) -> ItemList:
        """
        Returns the monthly econ results for a specific project id, scenario id,
        and econ run id.

        Since release 48.1 a run with no output parquet answers 409 (it answered 500).

        `columns` is REQUIRED by the API -- a request without it returns
        `MonthlyEconResultBadRequestError: "Columns are required"`. Pass the
        snake_case result column names to return, e.g.
        ['gross_oil_well_head_volume', 'net_income']; an invalid name returns a
        `MonthlyEconResultBadRequestError` naming a suggested column.

        https://docs.api.combocurve.com/api/get-monthly-econ-result-by-id

        The example response is large; see it on the docs page linked above.
        """
        if not columns:
            raise ValueError('columns is required; the API rejects a monthly-econ-results request without columns')

        filters = {'columns': ','.join(columns)}
        url = self.get_econ_run_monthly_econ_result_by_id_url(project_id, scenario_id, econ_run_id, filters)
        params = {'take': GET_LIMIT}

        return self._get_items(url, params)

    def update_econ_run_combo_names(self, econruns: ItemList, project_id: str, scenario_id: str) -> None:
        """
        Add combo names to the econ run data.
        """
        for i, run in enumerate(econruns):
            econ_run_id = str(run['id'])
            combo_names = self.get_econ_run_combo_names(project_id, scenario_id, econ_run_id)
            run['comboNames'] = combo_names
            # _ = run.pop('outputParams')
            econruns[i] = run

        return

    def post_econ_run_monthly_export(self, project_id: str, scenario_id: str, econ_run_id: str) -> str:
        """
        Create a monthly export for a specific project id, scenario id,
        econ run id, and returns a monthly export id to get the results.
        """
        url = self.get_econ_run_monthly_export_id_url(project_id, scenario_id, econ_run_id)

        items = self._post_items(url, data=[])
        id_ = str(items[0]['id'])

        return id_

    def get_econ_run_monthly_export(
        self, project_id: str, scenario_id: str, econ_run_id: str, monthly_export_id: str
    ) -> ItemList:
        """
        Returns a list of monthly exports for a specific project id,
        scenario id, econ run id, and monthly export id.
        """
        url = self.get_econ_run_monthly_export_url(project_id, scenario_id, econ_run_id, monthly_export_id)

        params = {
            'take': GET_LIMIT_MONTHLY_EXPORTS,
            'concurrency': CONCURRENCY_MONTHLY_EXPORTS,
        }
        items = self._get_items(url, params)

        results = cast('ItemList', items[0]['results'])

        results_flat = [result for result in (flatten_outputs(result) for result in results) if result is not None]
        return results_flat

    def get_stream_econ_run_monthly_export(
        self, project_id: str, scenario_id: str, econ_run_id: str, monthly_export_id: str
    ) -> Iterator[ItemList]:
        """
        Similar to `get_econ_run_monthly_export` but instead streams the data
        yielding chunks of 100 items at a time, where each item is a list of
        monthly exports for a specific project id, scenario id, econ run id,
        and monthly export id.
        """
        url = self.get_econ_run_monthly_export_url(project_id, scenario_id, econ_run_id, monthly_export_id)

        params = {
            'take': GET_LIMIT_MONTHLY_EXPORTS,
            'concurrency': CONCURRENCY_MONTHLY_EXPORTS,
        }
        iter_items = self._get_items_iterator(url, params)

        for items in iter_items:
            for item in items:
                results = cast('ItemList', item['results'])

                results_flat = [
                    result for result in (flatten_outputs(result) for result in results) if result is not None
                ]
                yield results_flat
