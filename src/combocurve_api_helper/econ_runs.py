from collections.abc import Iterator, Mapping
from types import MappingProxyType
from typing import Optional, cast

import requests

from .base import APIBase, Item, ItemList, _error_body

GET_LIMIT = 200
# Provenance: dev, 2026-12-14 (read-only GETs): the monthly-export read answered `take=2001` with 400 "`2001` is out
# of the valid range. Must be between 1 and 2000" and `take=2000` with the 404 of an export id that does not exist,
# so the range check passes 2000; the monthly-econ-results route answered `take=1000` with 200 and `take=1001` with
# 400 "Take must be less than or equal to 1000".
GET_LIMIT_MONTHLY_EXPORTS = 2000
GET_LIMIT_MONTHLY_RESULTS = 1000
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


_ECON_RUN_NOT_FOUND = 'EconRunNotFoundError'


def _names_a_missing_econ_run(response: requests.Response) -> bool:
    """True when an error body (`base._error_body`) names `EconRunNotFoundError`: its `name` or `code` is that
    name, or its `message` holds it."""
    body = _error_body(response)
    if body is None:
        return False
    if body.get('name') == _ECON_RUN_NOT_FOUND or body.get('code') == _ECON_RUN_NOT_FOUND:
        return True
    message = body.get('message')
    return isinstance(message, str) and _ECON_RUN_NOT_FOUND in message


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

    # Provenance: dev, 2026-12-14 (read-only GETs on a complete run of one combo): `comboName` of the run's combo,
    # `startDate` and `endDate` were accepted (200); `comboName=<no such combo>`, `startDate=2100-01-01` and
    # `endDate=1900-01-01` answered 404 `MonthlyEconResultNotFoundError` ("No monthly econ results found for econ run
    # ... in date range <start> to <end> [and combo name <name>]"), and `startDate=notadate` 400 "Start date must be in
    # the format YYYY-MM-DD". `take=1000` answered 200, `take=1001` 400. Narrowing by `comboName` on a run of several
    # combos was not observed (the dev run has one).
    def get_econ_run_monthly_econ_result_by_id(
        self,
        project_id: str,
        scenario_id: str,
        econ_run_id: str,
        columns: list[str],
        combo_name: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> ItemList:
        """
        Returns the monthly econ results for a specific project id, scenario id,
        and econ run id. Pages of 1,000 are requested (the route's maximum).

        Since release 48.1 a run with no output parquet answers 409 (it answered 500).

        `columns` is REQUIRED by the API -- a request without it returns
        `MonthlyEconResultBadRequestError: "Columns are required"`. Pass the
        snake_case result column names to return, e.g.
        ['gross_oil_well_head_volume', 'net_income']; an invalid name returns a
        `MonthlyEconResultBadRequestError` naming a suggested column.

        `combo_name` (sent as `comboName`) narrows the rows to that combo, as ComboCurve's C# SDK documents it; the
        narrowing was not observed (the run read live had one combo): only that the route accepts the run's combo
        name and answers 404 for a name the run does not have. `start_date` and `end_date` (`startDate`, `endDate`,
        `YYYY-MM-DD`) bound the months returned. A blank value is refused with `ValueError`. When nothing matches (a
        combo name the run does not have, or dates outside its months) the route answers 404
        `MonthlyEconResultNotFoundError`, which is raised as `requests.HTTPError`, not returned as an empty list. A
        date in another format answers 400.

        https://docs.api.combocurve.com/api/get-monthly-econ-result-by-id

        The example response is large; see it on the docs page linked above.
        """
        if not columns:
            raise ValueError('columns is required; the API rejects a monthly-econ-results request without columns')

        optional_filters = {
            'comboName': self._optional_nonblank_name(combo_name, 'combo_name'),
            'startDate': self._optional_nonblank_date(start_date, 'start_date'),
            'endDate': self._optional_nonblank_date(end_date, 'end_date'),
        }
        filters = {'columns': ','.join(columns)}
        filters.update({key: value for key, value in optional_filters.items() if value is not None})
        url = self.get_econ_run_monthly_econ_result_by_id_url(project_id, scenario_id, econ_run_id, filters)
        params = {'take': GET_LIMIT_MONTHLY_RESULTS}

        return self._get_items(url, params)

    # Provenance: dev, 2026-12-14 (read-only GETs): both runs of the dev scenario were `complete` with one-liners and
    # answered combo-names with 200; a run id that does not exist answered 404 `EconRunNotFoundError`. No run without
    # one-liners was there to read, so the 404 for such a run is the C# SDK's statement, not verified live.
    def update_econ_run_combo_names(self, econruns: ItemList, project_id: str, scenario_id: str) -> None:
        """
        Add combo names to the econ run data, as `comboNames` on each run.

        A combo-names read that answers 404 naming `EconRunNotFoundError` (in the error body's `name`, `code` or
        `message`) is raised: the run does not exist (deleted since it was listed, say). Any other 404 gives the
        run `comboNames: []`, and every other error is raised. ComboCurve's C# SDK documents that the route
        answers 404 when the run has no one-liner documents (a failed, running or cleared run); that 404 is not
        verified live. Without this, one such run failed the whole `get_econ_runs` listing.
        `get_econ_run_combo_names` called alone still raises on every 404.
        """
        for i, run in enumerate(econruns):
            econ_run_id = str(run['id'])
            try:
                combo_names = self.get_econ_run_combo_names(project_id, scenario_id, econ_run_id)
            except requests.HTTPError as error:
                if error.response is None or error.response.status_code != 404:
                    raise
                if _names_a_missing_econ_run(error.response):
                    raise
                combo_names = []
            run['comboNames'] = combo_names
            # _ = run.pop('outputParams')
            econruns[i] = run

        return

    def post_econ_run_monthly_export(
        self,
        project_id: str,
        scenario_id: str,
        econ_run_id: str,
        combo_name: Optional[str] = None,
        date: Optional[str] = None,
        well: Optional[str] = None,
    ) -> str:
        """
        Create a monthly export for a specific project id, scenario id,
        econ run id, and returns a monthly export id to get the results.

        `combo_name`, `date` and `well` limit the export to one combo, one month (`YYYY-MM-DD`) and one well. They
        are sent as the query keys `comboName`, `date` and `well` (the request has no body), as ComboCurve's C#
        SDK documents them; not verified live (verifying needs a POST). A blank value is refused with `ValueError`;
        the combo name is sent as given, the date and the well id stripped. `count_econ_run_monthly_exports` passes
        its `filters` to the HEAD route on the same path; that the HEAD route accepts these three keys is not
        verified.

        A success answer with no `id` raises `RuntimeError`: the export may have been created, but there is no id
        to read it with.
        """
        optional_filters = {
            'comboName': self._optional_nonblank_name(combo_name, 'combo_name'),
            'date': self._optional_nonblank_date(date, 'date'),
            'well': self._optional_nonblank(well, 'well'),
        }
        filters = {key: value for key, value in optional_filters.items() if value is not None}
        url = self.get_econ_run_monthly_export_id_url(project_id, scenario_id, econ_run_id, filters or None)

        # The route takes no body; `_post_items` refuses an empty `data`.
        export = self._send_for_item('post', url)
        export_id = export.get('id')
        if export_id is None or self._is_blank(export_id):
            raise RuntimeError(
                f'POST {url} answered with a success status and no id: the monthly export may have been created, '
                f'but the response carried no id to read it with (response keys: {sorted(export)})'
            )

        return str(export_id)

    def get_econ_run_monthly_export(
        self, project_id: str, scenario_id: str, econ_run_id: str, monthly_export_id: str
    ) -> ItemList:
        """
        Returns a list of monthly exports for a specific project id,
        scenario id, econ run id, and monthly export id: the flattened `results` of every page (each page
        is one `{results, ...}` object; only the first page's rows were returned before).
        """
        return [
            row
            for page in self.get_stream_econ_run_monthly_export(project_id, scenario_id, econ_run_id, monthly_export_id)
            for row in page
        ]

    def get_stream_econ_run_monthly_export(
        self, project_id: str, scenario_id: str, econ_run_id: str, monthly_export_id: str
    ) -> Iterator[ItemList]:
        """
        Similar to `get_econ_run_monthly_export` but instead streams the data
        yielding chunks of up to 2,000 items at a time, where each item is a list of
        monthly exports for a specific project id, scenario id, econ run id,
        and monthly export id.
        """
        url = self.get_econ_run_monthly_export_url(project_id, scenario_id, econ_run_id, monthly_export_id)

        params = {
            'take': GET_LIMIT_MONTHLY_EXPORTS,
            'concurrency': CONCURRENCY_MONTHLY_EXPORTS,
        }
        iter_items = self.iter_pages(url, params)

        for items in iter_items:
            for item in items:
                results = cast('ItemList', item['results'])

                results_flat = [
                    result for result in (flatten_outputs(result) for result in results) if result is not None
                ]
                yield results_flat
