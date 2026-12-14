from collections.abc import Sequence
from typing import Optional

from .base import JOB_POLL_SECONDS, JOB_WAIT_TIMEOUT_SECONDS, APIBase, Item

WELL_CALCS_RUN_LIMIT = 1000  # wells per run request: the route answers 400 above it (verified live 2026-12-08)

# The `resolution` values the route accepts; its 400 for any other value lists exactly these four (verified live
# 2026-12-08). A body without `resolution` is accepted too: the server picks its default.
WELL_CALCS_RESOLUTIONS = ('monthly_only', 'monthly_preference', 'daily_only', 'daily_preference')


# Provenance: the two scopes take different ids (verified live 2026-12-08).
class WellCalcs(APIBase):
    """
    Well calcs runs (ComboCurve release 48.1): the same calculation as Run Well Calcs in the ComboCurve UI. It
    refreshes the calculated well headers: months produced, cumulative volumes, first 6 and 12 months, last 12
    months, last month, and their per-perforated-interval variants.

    **Production written or deleted through the API does not refresh these headers.** Run well calcs once
    after a load, with the affected wells in one request of at most 1,000 (a longer list is refused, not split;
    send several requests), rather than after each write.

    A run is asynchronous: the POST answers 202 with `{"jobId": ...}` at once, and the run goes on after. Poll
    the job with `get_well_calcs_run_status` / `get_project_well_calcs_run_status`, or wait with
    `wait_for_well_calcs_run` / `wait_for_project_well_calcs_run`. Only runs started through the API can be
    polled. One request is one job: more than 1,000 wells are refused with `ValueError` before anything is
    sent, and the list is never split into several jobs, so the caller decides how to batch.

    The two scopes take different ids: the company route takes company well ids and answers 400
    `WellCalcsRunWellsNotFoundError` for a project well id; the project route takes the ids that
    `get_project_wells` returns and answers 400 for a company well id. The request is rejected without starting
    a run when any well is not of the scope.
    """

    ######
    # URLs
    ######

    def post_well_calcs_run_url(self) -> str:
        """
        Returns the API url that starts a company well calcs run.
        """
        return f'{self.API_BASE_URL}/well-calcs/run'

    def get_well_calcs_run_status_url(self, job_id: str) -> str:
        """
        Returns the API url of a company well calcs run, from its job id.
        """
        return f'{self.API_BASE_URL}/well-calcs/run/{job_id}'

    def post_project_well_calcs_run_url(self, project_id: str) -> str:
        """
        Returns the API url that starts a well calcs run for the wells of a project.
        """
        return f'{self.API_BASE_URL}/projects/{project_id}/well-calcs/run'

    def get_project_well_calcs_run_status_url(self, project_id: str, job_id: str) -> str:
        """
        Returns the API url of a project well calcs run, from its job id.
        """
        return f'{self.API_BASE_URL}/projects/{project_id}/well-calcs/run/{job_id}'

    ###########
    # Shared helpers
    ###########

    def _start_well_calcs_run(self, url: str, wells: Sequence[str], resolution: Optional[str]) -> Item:
        """Starts one run of `url` for `wells` and returns `{"jobId": ...}`. Refuses an empty or blank well list,
        more than `WELL_CALCS_RUN_LIMIT` wells and an unknown `resolution` before sending."""
        well_ids = self._require_id_sequence(wells, 'wells')
        self._require_at_most(len(well_ids), WELL_CALCS_RUN_LIMIT, 'wells', 'wells')
        body: Item = {'wells': well_ids}
        if resolution is not None:
            if resolution not in WELL_CALCS_RESOLUTIONS:
                raise ValueError(f'resolution must be one of {WELL_CALCS_RESOLUTIONS}, not {resolution!r}')
            body['resolution'] = resolution
        return self._send_for_item('post', url, body)

    ###########
    # API calls
    ###########

    # Provenance: a 1,001st well is a 400 from the route, verified live 2026-12-08.
    def post_well_calcs_run(self, wells: Sequence[str], resolution: Optional[str] = None) -> Item:
        """
        Starts one asynchronous well calcs run for company wells and returns `{"jobId": ...}` (202).

        `wells` is a sequence of company well ids: at most 1,000 (a 1,001st is a 400 from the route), all
        company wells (any other id is a 400 and no run starts). Refused locally before sending: an empty
        `wells`, an empty id, a bare `str`, more than 1,000 wells and a `resolution` outside `monthly_only`,
        `monthly_preference`, `daily_only` and `daily_preference`. The list is sent as ONE request, so one job;
        it is not split. `resolution` left as None sends none and the server applies its default. Production
        written through the API does not refresh the calculated headers: call this once after a load. A tenant
        with too many runs in progress answers 429.

        https://docs.api.combocurve.com/api/post-well-calcs-run

        Example response:
        {
            "jobId": "5e272d38b78910dd2a1bd691"
        }
        """
        return self._start_well_calcs_run(self.post_well_calcs_run_url(), wells, resolution)

    # Provenance: seen live 2026-12-08: `pending` (progress 0, no `completedAt`), then `successful` (progress 100,
    # `result: {"wellCount": n}`); a run of one or two wells finished within about two seconds.
    def get_well_calcs_run_status(self, job_id: str) -> Item:
        """
        Returns the status of a company well calcs run started through the API: `jobId`, `status`, `progress` (0
        to 100), `createdAt`, `startedAt`, `completedAt` and, when final, `result` (`wellCount`) or `error`. A
        run of one or two wells read `pending` (progress 0, no `completedAt`), then `successful` (progress 100,
        `result: {"wellCount": n}`). A job id that is not a company run, a project run's included, answers 404
        `WellCalcsRunNotFoundError`.

        https://docs.api.combocurve.com/api/get-well-calcs-run-status

        Example response:
        {
            "jobId": "5e272d38b78910dd2a1bd691",
            "status": "successful",
            "progress": 123,
            "createdAt": "2020-01-01T00:00:00.000Z",
            "startedAt": "2020-01-01T00:00:00.000Z",
            "completedAt": "2020-01-01T00:00:00.000Z",
            "result": {
                "wellCount": 123
            },
            "error": "string"
        }
        """
        return self._get_items(self.get_well_calcs_run_status_url(job_id))[0]

    # Provenance: seen live 2026-12-08: `successful` for a good run, and a run of one or two wells finished within
    # about two seconds (the duration guide in the docstring).
    def wait_for_well_calcs_run(
        self, job_id: str, timeout_seconds: float = JOB_WAIT_TIMEOUT_SECONDS, poll_seconds: float = JOB_POLL_SECONDS
    ) -> Item:
        """
        Polls `get_well_calcs_run_status` at growing intervals from `poll_seconds` until the run is no longer `pending`
        or `running`, and returns it; check its `status` (`successful` for a good run) and `error`. Raises
        `TimeoutError` when it has not finished within `timeout_seconds`. Not an API route: it calls the status
        route repeatedly.

        As a guide for `timeout_seconds`: the runs of one or two wells seen finished within about two seconds.
        """
        return self._wait_for_job(
            lambda: self.get_well_calcs_run_status(job_id), timeout_seconds, poll_seconds, f'well calcs run {job_id}'
        )

    # Provenance: the 400 `WellCalcsRunWellsNotFoundError` for a company well id was verified live 2026-12-08.
    def post_project_well_calcs_run(
        self, project_id: str, wells: Sequence[str], resolution: Optional[str] = None
    ) -> Item:
        """
        Starts one asynchronous well calcs run for wells of a project and returns `{"jobId": ...}` (202).
        `wells` are PROJECT well ids, the `id` values of `get_project_wells`; a company well id is a 400
        `WellCalcsRunWellsNotFoundError` and no run starts. Same limit (1,000), local refusals, single request
        and `resolution` as `post_well_calcs_run`. An unknown project answers 404.

        https://docs.api.combocurve.com/api/post-project-well-calcs-run

        Example response:
        {
            "jobId": "5e272d38b78910dd2a1bd691"
        }
        """
        return self._start_well_calcs_run(self.post_project_well_calcs_run_url(project_id), wells, resolution)

    # Provenance: seen live 2026-12-08: `successful`, progress 100, `result` `{"wellCount": n}`.
    def get_project_well_calcs_run_status(self, project_id: str, job_id: str) -> Item:
        """
        Returns the status of a project well calcs run started through the API. Same shape and statuses as
        `get_well_calcs_run_status`: a good run reads `successful`, progress 100, `result` `{"wellCount": n}`.

        https://docs.api.combocurve.com/api/get-project-well-calcs-run-status

        Example response:
        {
            "jobId": "5e272d38b78910dd2a1bd691",
            "status": "successful",
            "progress": 123,
            "createdAt": "2020-01-01T00:00:00.000Z",
            "startedAt": "2020-01-01T00:00:00.000Z",
            "completedAt": "2020-01-01T00:00:00.000Z",
            "result": {
                "wellCount": 123
            },
            "error": "string"
        }
        """
        return self._get_items(self.get_project_well_calcs_run_status_url(project_id, job_id))[0]

    def wait_for_project_well_calcs_run(
        self,
        project_id: str,
        job_id: str,
        timeout_seconds: float = JOB_WAIT_TIMEOUT_SECONDS,
        poll_seconds: float = JOB_POLL_SECONDS,
    ) -> Item:
        """
        Polls `get_project_well_calcs_run_status` at growing intervals from `poll_seconds` until the run is no longer
        `pending` or `running`, and returns it (see `wait_for_well_calcs_run`). Raises `TimeoutError` when it has not
        finished within `timeout_seconds`. Not an API route.
        """
        return self._wait_for_job(
            lambda: self.get_project_well_calcs_run_status(project_id, job_id),
            timeout_seconds,
            poll_seconds,
            f'well calcs run {job_id}',
        )
