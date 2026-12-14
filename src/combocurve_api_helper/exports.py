from typing import Optional

from ._deprecation import warn_deprecated
from .base import APIBase, Item

# The async export routes live under /v2 (every other route in this package is /v1);
# their URLs use `APIBase.API_BASE_URL_V2`.
#
# Job statuses, seen live 2026-11-22: the forecast kinds read `running` from the first poll, then
# `successful`; the econ kinds go `pending` -> `complete`. Both waiting statuses are
# `base.RUNNING_JOB_STATUSES`, so the `wait_for_export_*` methods use `APIBase._wait_for_job`. What each job
# read answered for a failed export and an unknown job id is in the Provenance comment above its method.

# Longer than the 10 minutes after which the server marks an econ export that has written no file as
# `failed` (the collection's description), so a wait sees that `failed` rather than timing out first.
EXPORT_WAIT_TIMEOUT_SECONDS = 900.0
EXPORT_POLL_SECONDS = 2.0
EXPORT_WELLS_LIMIT = 25000  # wells per forecast-parameters or forecast-volumes export (release 48.1, 400 above)
EXPORT_EXPIRATION_HOURS_MAX = 24  # `expirationHours` on the job reads: 1 to 24 (dev, 2026-12-14)


# Provenance: dev, 2026-12-14 (read-only GETs of a job id that does not exist, on the econ-monthly and
# forecast-volumes job reads): `expirationHours` of 1 and 24, and none, answered 200 `status: "failed"`; 0, 25 and
# `x` answered 400 `InvalidExpirationHoursError` "expirationHours must be an integer between 1 and 24". The signed
# url lifetime it sets was not observed (no export was made).
def _expiration_hours_filter(expiration_hours: int) -> dict[str, str]:
    """The `expirationHours` query filter of a v2 export job read, or `ValueError` for a value outside 1 to 24 (the
    route's own range, which it answers with 400)."""
    hours = APIBase._require_whole_number(expiration_hours, 'expiration_hours', 1, EXPORT_EXPIRATION_HOURS_MAX)
    return {'expirationHours': str(hours)}


class Exports(APIBase):
    ######
    # URLs
    ######

    def get_v2_export_url(self, kind: str) -> str:
        """
        Returns the API url for submitting a v2 async export of the given kind
        ('forecast-parameters', 'forecast-volumes', 'econ-monthly', 'econ-one-liners').
        """
        return f'{self.API_BASE_URL_V2}/exports/{kind}'

    def get_v2_export_by_job_id_url(self, kind: str, job_id: str) -> str:
        """
        Returns the API url for polling a v2 async export job of the given kind.
        """
        base_url = self.get_v2_export_url(kind)
        return f'{base_url}/{job_id}'

    def get_exports_url(self) -> str:
        """
        Returns the API url for the v1 top-level exports endpoint.
        """
        return f'{self.API_BASE_URL}/exports'

    ###########
    # API calls
    ###########

    def _post_v2_export(self, kind: str, data: Item) -> Item:
        """
        Submits a v2 async export of `kind` (single-object body) and returns the
        job carrying its job id; poll `_get_v2_export` for status/results.
        """
        return self._send_for_item('post', self.get_v2_export_url(kind), data)

    def _get_v2_export(self, kind: str, job_id: str, expiration_hours: Optional[int] = None) -> Item:
        """
        Returns the status/result of a v2 async export job of `kind` from its job id. `expiration_hours`, when
        given, is sent as `expirationHours` after the check in `_expiration_hours_filter`.
        """
        url = self.get_v2_export_by_job_id_url(kind, job_id)
        if expiration_hours is not None:
            url += self._build_params_string(_expiration_hours_filter(expiration_hours))
        return self._send_for_item('get', url)

    def _wait_for_v2_export(
        self,
        kind: str,
        job_id: str,
        timeout_seconds: float,
        poll_seconds: float,
        expiration_hours: Optional[int] = None,
    ) -> Item:
        """
        Polls a v2 export job of `kind` until its status is no longer `pending` or `running`; returns the
        last job read. `expiration_hours`, when given, is sent on every poll; `_get_v2_export` checks it
        (`_expiration_hours_filter`) before the first poll is sent.
        """
        return self._wait_for_job(
            lambda: self._get_v2_export(kind, job_id, expiration_hours),
            timeout_seconds,
            poll_seconds,
            f'{kind} export job {job_id}',
        )

    # Provenance: a body with `fileType: "csv"` was accepted and still wrote a `parquet` file (live 2026-11-22); a
    # trigger naming a forecast or an econ run not in the project or scenario answered 404 (live 2026-11-22).
    def post_export_forecast_parameters(self, data: Item) -> Item:
        """
        Starts an async export of a forecast's segment parameters to a file and returns `{"jobId": ...}`;
        wait for it with `wait_for_export_forecast_parameters`, or poll
        `get_export_forecast_parameters_by_job_id`. `data` takes `projectId`, `forecastId`, and optional
        `fileType`, `phases` (per-phase `startDate`), `adjustParameters` and `options` (`series`,
        `wells`); `options.wells` limits the export to those wells. A body with `fileType: "csv"` was
        accepted and still wrote a `parquet` file (seen once).

        Since release 48.1 `options.wells` holds at most 25,000 wells (a longer list answers 400); more is
        refused with `ValueError` before any request.

        The trigger answers 202 with `{"jobId": ...}` only. At most 5 triggers per 60 seconds per export
        kind and tenant (the collection's description); a 429 is retried by the transport. A trigger that
        names a forecast or an econ run that is not in the project or scenario answers 404 at once, and
        no job is made. No docs link: the collection names this operation with spaces, which no `/api/<slug>`
        link can carry.
        """
        options = data.get('options')
        if isinstance(options, dict):
            wells = options.get('wells')
            if isinstance(wells, (list, tuple)):
                self._require_at_most(len(wells), EXPORT_WELLS_LIMIT, 'options.wells', 'wells')
        return self._post_v2_export('forecast-parameters', data)

    # Provenance: seen live (2026-11-22): `running` from the first poll, then `successful` about 60 to 80 seconds after
    # the trigger for one well; that job's `result` held `fileUrls` signed with `X-Goog-Expires=86400`, `fileType`,
    # `project`, `forecast` and `user`. A job id the server did not know read `status: "failed"` with HTTP 200, not
    # 404 (same day).
    def get_export_forecast_parameters_by_job_id(self, job_id: str, expiration_hours: Optional[int] = None) -> Item:
        """
        Returns a forecast-parameters export job: `status`, `runDate` and `result`. In the export of one well that
        was watched, the job read `running` from the first poll, then `successful`, and its `result` had
        `fileUrls` (one signed download url per file, signed for 24 hours: `X-Goog-Expires=86400`), `fileType`,
        `project`, `forecast` and `user`. A job id the server did not know read as `status: "failed"` with HTTP
        200 in the probe, not 404; a failed job's `result` may carry an `error` message. Wait with
        `wait_for_export_forecast_parameters`.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` (1 to 24, sent as `expirationHours`) sets how long the signed `fileUrls` stay valid, as
        ComboCurve's C# SDK documents it (default 24); that lifetime was not observed, only the 1 to 24 range was
        verified. A value that is not a whole number from 1 to 24 is refused with `ValueError` before any request
        (the route answers 0, 25 or a non-number with 400 `InvalidExpirationHoursError`).
        """
        return self._get_v2_export('forecast-parameters', job_id, expiration_hours)

    # Provenance: an export of one well took about 60 to 80 seconds (live 2026-11-22).
    def wait_for_export_forecast_parameters(
        self,
        job_id: str,
        timeout_seconds: float = EXPORT_WAIT_TIMEOUT_SECONDS,
        poll_seconds: float = EXPORT_POLL_SECONDS,
        expiration_hours: Optional[int] = None,
    ) -> Item:
        """
        Polls `get_export_forecast_parameters_by_job_id` at growing intervals from `poll_seconds` until the job is no
        longer `pending` or `running`, and returns it; check its `status`: `successful` for a good export (the
        file urls are in `result.fileUrls`), `failed` otherwise. Raises `TimeoutError` when it has not
        finished within `timeout_seconds`. Not an API route: it calls the job route repeatedly.

        As a guide for `timeout_seconds`: an export of one well has taken about 60 to 80 seconds.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` is sent on every poll, as the job read sends it (1 to 24; a value outside that range is
        refused with `ValueError` before the first poll).
        """
        return self._wait_for_v2_export('forecast-parameters', job_id, timeout_seconds, poll_seconds, expiration_hours)

    # Provenance: the `failed` job with no `error` message for a `wells` id not in the forecast was seen live
    # 2026-11-22; a trigger naming a forecast or an econ run not in the project or scenario answered 404 (live
    # 2026-11-22).
    def post_export_forecast_volumes(self, data: Item) -> Item:
        """
        Starts an async export of forecast (and optionally production) volumes to a file and returns
        `{"jobId": ...}`; wait for it with `wait_for_export_forecast_volumes`, or poll
        `get_export_forecast_volumes_by_job_id`. `data` takes `projectId`, `forecastId`, and optional
        `phases`, `wells`, `fileType`, `mergeForecastAndProduction`, and `forecast` / `production`
        windows (`resolution`, `start`, `end`). Besides the trigger rate limit, the collection states a
        cap of 10 forecast-volume exports queued or running per tenant (429 beyond it). A `wells` id
        that is not in the forecast is accepted at the trigger; the job then read `failed` within
        seconds, with no `error` message (seen once).

        Since release 48.1 `wells` holds at most 25,000 wells (a longer list answers 400); more is refused
        with `ValueError` before any request.

        The trigger answers 202 with `{"jobId": ...}` only. At most 5 triggers per 60 seconds per export
        kind and tenant (the collection's description); a 429 is retried by the transport. A trigger that
        names a forecast or an econ run that is not in the project or scenario answers 404 at once, and
        no job is made. No docs link: the collection names this operation with spaces, which no `/api/<slug>`
        link can carry.
        """
        wells = data.get('wells')
        if isinstance(wells, (list, tuple)):
            self._require_at_most(len(wells), EXPORT_WELLS_LIMIT, 'wells', 'wells')
        return self._post_v2_export('forecast-volumes', data)

    # Provenance: seen live (2026-11-22): `running` from the first poll, then `successful` about 60 to 80 seconds after
    # the trigger for one well and one year of monthly volumes, with `result` keys `fileUrls`, `fileType`, `project`,
    # `forecast` and `user`; a failed forecast-volumes job's `result` held only `fileType`. A job id the server did
    # not know read `status: "failed"` with HTTP 200, not 404 (same day).
    def get_export_forecast_volumes_by_job_id(self, job_id: str, expiration_hours: Optional[int] = None) -> Item:
        """
        Returns a forecast-volumes export job: `status`, `runDate` and `result`. In the export of one well that
        was watched, the job read `running` from the first poll, then `successful`, and its `result` had
        `fileUrls` (one signed download url per file), `fileType`, `project`, `forecast` and `user`. The one
        failed job seen held only `fileType` in its `result`. A job id the server did not know read as
        `status: "failed"` with HTTP 200 in the probe, not 404. Wait with `wait_for_export_forecast_volumes`.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` (1 to 24, sent as `expirationHours`) sets how long the signed `fileUrls` stay valid, as
        ComboCurve's C# SDK documents it (default 24); that lifetime was not observed, only the 1 to 24 range was
        verified. A value that is not a whole number from 1 to 24 is refused with `ValueError` before any request
        (the route answers 0, 25 or a non-number with 400 `InvalidExpirationHoursError`).
        """
        return self._get_v2_export('forecast-volumes', job_id, expiration_hours)

    # Provenance: an export of one well took about 60 to 80 seconds (live 2026-11-22).
    def wait_for_export_forecast_volumes(
        self,
        job_id: str,
        timeout_seconds: float = EXPORT_WAIT_TIMEOUT_SECONDS,
        poll_seconds: float = EXPORT_POLL_SECONDS,
        expiration_hours: Optional[int] = None,
    ) -> Item:
        """
        Polls `get_export_forecast_volumes_by_job_id` at growing intervals from `poll_seconds` until the job is no
        longer `pending` or `running`, and returns it; check its `status`: `successful` for a good export (the
        file urls are in `result.fileUrls`), `failed` otherwise. Raises `TimeoutError` when it has not
        finished within `timeout_seconds`. Not an API route: it calls the job route repeatedly.

        As a guide for `timeout_seconds`: an export of one well has taken about 60 to 80 seconds.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` is sent on every poll, as the job read sends it (1 to 24; a value outside that range is
        refused with `ValueError` before the first poll).
        """
        return self._wait_for_v2_export('forecast-volumes', job_id, timeout_seconds, poll_seconds, expiration_hours)

    # Provenance: one trigger answered a 500 that did not repeat on the next tries (live 2026-11-22); a trigger naming a
    # forecast or an econ run not in the project or scenario answered 404 (live 2026-11-22).
    def post_export_econ_monthly(self, data: Item) -> Item:
        """
        Starts an async export of an econ run's monthly results to a file and returns `{"jobId": ...}`;
        wait for it with `wait_for_export_econ_monthly`, or poll `get_export_econ_monthly_by_job_id`.
        `data` takes `projectId`, `scenarioId`, `runId`, and optional `fileType` and `timeZone`; the
        export covers the whole run (the body has no well filter). One trigger answered a 500 that did
        not repeat on the next tries; a POST is not sent again, so such a 500 is raised.

        Since release 48.1 an econ export for a run with no output parquet is rejected with a clear error.

        The trigger answers 202 with `{"jobId": ...}` only. At most 5 triggers per 60 seconds per export
        kind and tenant (the collection's description); a 429 is retried by the transport. A trigger that
        names a forecast or an econ run that is not in the project or scenario answers 404 at once, and
        no job is made. No docs link: the collection names this operation with spaces, which no `/api/<slug>`
        link can carry.
        """
        return self._post_v2_export('econ-monthly', data)

    # Provenance: seen live (2026-11-22): `pending`, then `complete` about 65 to 75 seconds after the first trigger for
    # a small run, with `result` keys `fileUrls`, `fileType`, `project`, `scenario`, `run` and `user`; a second export
    # of the same run read `complete` at the first poll. A job id the server did not know read `status: "failed"` with
    # HTTP 200 and `result.error` `"Job <id> not found"` (same day).
    def get_export_econ_monthly_by_job_id(self, job_id: str, expiration_hours: Optional[int] = None) -> Item:
        """
        Returns an econ-monthly export job: `status`, `runDate` and `result`. The first export watched read
        `pending`, then `complete`; a second export of the same run read `complete` at the first poll. The final
        status seen was `complete` (not `successful`, as the forecast kinds). The `complete` jobs seen had
        `result` keys `fileUrls` (one signed download url per file), `fileType`, `project`, `scenario`, `run` and
        `user`. The server marks a job that writes no file within 10 minutes `failed` (the collection's
        description). A job id the server did not know read as `status: "failed"` with HTTP 200 and
        `result.error` `"Job <id> not found"` in the probe. Wait with `wait_for_export_econ_monthly`.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` (1 to 24, sent as `expirationHours`) sets how long the signed `fileUrls` stay valid, as
        ComboCurve's C# SDK documents it (default 24); that lifetime was not observed, only the 1 to 24 range was
        verified. A value that is not a whole number from 1 to 24 is refused with `ValueError` before any request
        (the route answers 0, 25 or a non-number with 400 `InvalidExpirationHoursError`).
        """
        return self._get_v2_export('econ-monthly', job_id, expiration_hours)

    # Provenance: a small run took about 65 to 75 seconds (live 2026-11-22).
    def wait_for_export_econ_monthly(
        self,
        job_id: str,
        timeout_seconds: float = EXPORT_WAIT_TIMEOUT_SECONDS,
        poll_seconds: float = EXPORT_POLL_SECONDS,
        expiration_hours: Optional[int] = None,
    ) -> Item:
        """
        Polls `get_export_econ_monthly_by_job_id` at growing intervals from `poll_seconds` until the job is no longer
        `pending` or `running`, and returns it; check its `status`: `complete` for a good export (the file
        urls are in `result.fileUrls`), `failed` otherwise. Raises `TimeoutError` when it has not finished
        within `timeout_seconds`; the default (900) outlasts the server's 10-minute limit, so a stuck
        export comes back `failed` rather than as a timeout. Not an API route: it calls the job route
        repeatedly.

        As a guide for `timeout_seconds`: an export of a small run has taken about 65 to 75 seconds.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` is sent on every poll, as the job read sends it (1 to 24; a value outside that range is
        refused with `ValueError` before the first poll).
        """
        return self._wait_for_v2_export('econ-monthly', job_id, timeout_seconds, poll_seconds, expiration_hours)

    # Provenance: A trigger naming a forecast or an econ run not in the project or scenario answered 404 (live
    # 2026-11-22).
    def post_export_econ_one_liners(self, data: Item) -> Item:
        """
        Starts an async export of an econ run's one-liners to a file and returns `{"jobId": ...}`; wait
        for it with `wait_for_export_econ_one_liners`, or poll `get_export_econ_one_liners_by_job_id`.
        `data` takes `projectId`, `scenarioId`, `runId`, and optional `fileType` and `timeZone`; the
        export covers the whole run (the body has no well filter).

        Since release 48.1 an econ export for a run with no output parquet is rejected with a clear error.

        The trigger answers 202 with `{"jobId": ...}` only. At most 5 triggers per 60 seconds per export
        kind and tenant (the collection's description); a 429 is retried by the transport. A trigger that
        names a forecast or an econ run that is not in the project or scenario answers 404 at once, and
        no job is made. No docs link: the collection names this operation with spaces, which no `/api/<slug>`
        link can carry.
        """
        return self._post_v2_export('econ-one-liners', data)

    # Provenance: seen live (2026-11-22): `pending`, then `complete` about 70 seconds after the trigger for a small run,
    # with `result` keys `fileUrls`, `fileType`, `projectId`, `scenarioId`, `runId` and `user`. A job id the server did
    # not know read `status: "failed"` with HTTP 200 and `result.error` `"Job <id> not found"` (same day).
    def get_export_econ_one_liners_by_job_id(self, job_id: str, expiration_hours: Optional[int] = None) -> Item:
        """
        Returns an econ-one-liners export job: `status`, `runDate` and `result`. In the export of a small run that
        was watched, the job read `pending`, then `complete` (not `successful`, as the forecast kinds), and its
        `result` had `fileUrls` (one signed download url per file), `fileType`, `projectId`, `scenarioId`, `runId`
        and `user` (the econ monthly job seen names these `project`, `scenario`, `run`). The server marks a job
        that writes no file within 10 minutes `failed` (the collection's description). A job id the server did not
        know read as `status: "failed"` with HTTP 200 and `result.error` `"Job <id> not found"` in the probe. Wait
        with `wait_for_export_econ_one_liners`.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` (1 to 24, sent as `expirationHours`) sets how long the signed `fileUrls` stay valid, as
        ComboCurve's C# SDK documents it (default 24); that lifetime was not observed, only the 1 to 24 range was
        verified. A value that is not a whole number from 1 to 24 is refused with `ValueError` before any request
        (the route answers 0, 25 or a non-number with 400 `InvalidExpirationHoursError`).
        """
        return self._get_v2_export('econ-one-liners', job_id, expiration_hours)

    # Provenance: a small run took about 70 seconds (live 2026-11-22).
    def wait_for_export_econ_one_liners(
        self,
        job_id: str,
        timeout_seconds: float = EXPORT_WAIT_TIMEOUT_SECONDS,
        poll_seconds: float = EXPORT_POLL_SECONDS,
        expiration_hours: Optional[int] = None,
    ) -> Item:
        """
        Polls `get_export_econ_one_liners_by_job_id` at growing intervals from `poll_seconds` until the job is no longer
        `pending` or `running`, and returns it; check its `status`: `complete` for a good export (the file
        urls are in `result.fileUrls`), `failed` otherwise. Raises `TimeoutError` when it has not finished
        within `timeout_seconds`; the default (900) outlasts the server's 10-minute limit, so a stuck
        export comes back `failed` rather than as a timeout. Not an API route: it calls the job route
        repeatedly.

        As a guide for `timeout_seconds`: an export of a small run has taken about 70 seconds.

        Since release 48.1 a failed or expired export reads `failed` at once.

        `expiration_hours` is sent on every poll, as the job read sends it (1 to 24; a value outside that range is
        refused with `ValueError` before the first poll).
        """
        return self._wait_for_v2_export('econ-one-liners', job_id, timeout_seconds, poll_seconds, expiration_hours)

    def post_export(self, data: Item) -> Item:
        """
        Deprecated: ComboCurve stops the v1 exports route on 2027-01-04. Use `post_export_econ_monthly`,
        `post_export_econ_one_liners`, `post_export_forecast_parameters` or `post_export_forecast_volumes`.

        Submits a v1 top-level export request (single-object body, e.g.
        {'exportType': ..., 'expirationHours': ...}); returns the export job.

        https://docs.api.combocurve.com/api/post-exports

        Example data:
        {
            "exportType": "monthlyCombinedVolumeExport",
            "expirationHours": 24
        }

        Example response:
        {
            "exportType": "string",
            "fileType": "string",
            "fileUrls": [
                "string"
            ]
        }
        """
        warn_deprecated(
            'post_export uses the v1 exports route, which ComboCurve stops on 2027-01-04; use '
            'post_export_econ_monthly, post_export_econ_one_liners, post_export_forecast_parameters '
            'or post_export_forecast_volumes.'
        )
        return self._send_for_item('post', self.get_exports_url(), data)
