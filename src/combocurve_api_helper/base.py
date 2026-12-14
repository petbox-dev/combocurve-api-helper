import datetime
import operator
import threading
import time
import warnings
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, ClassVar, Optional, Union
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import requests
from more_itertools import chunked
from requests import Response
from requests.structures import CaseInsensitiveDict
from typing_extensions import Self, TypeAlias, TypedDict

from . import config
from ._batch import (
    BatchChunk,
    BatchProgressCallbackError,
    BatchWriteResult,
    ChunkSpec,
    _RateLimitState,
    _whole_chunk_failure,
)
from ._deprecation import warn_deprecated
from ._partial_write import PartialWriteError, partial_write_error

# The transport policy and I/O (timeouts, connection and status retries, the call deadline, `Link`
# pagination, the batch-chunk send loop) live in `_transport`. These names are re-exported because tests
# and callers import them from `base`.
from ._transport import _CALL_DEADLINE_SECONDS as _CALL_DEADLINE_SECONDS
from ._transport import _CONNECTION_BACKOFF_SECONDS as _CONNECTION_BACKOFF_SECONDS
from ._transport import _GATEWAY_BACKOFF_SECONDS as _GATEWAY_BACKOFF_SECONDS
from ._transport import _MAX_CONNECTION_RETRIES as _MAX_CONNECTION_RETRIES
from ._transport import _MAX_REQUEST_RETRIES as _MAX_REQUEST_RETRIES
from ._transport import _MAX_RETRY_AFTER_SECONDS as _MAX_RETRY_AFTER_SECONDS
from ._transport import _RATE_LIMIT_DEFAULT_PAUSE_SECONDS as _RATE_LIMIT_DEFAULT_PAUSE_SECONDS
from ._transport import _READ_ONLY_METHODS as _READ_ONLY_METHODS
from ._transport import _REQUEST_TIMEOUT_SECONDS as _REQUEST_TIMEOUT_SECONDS
from ._transport import _RETRYABLE_GATEWAY_STATUSES as _RETRYABLE_GATEWAY_STATUSES
from ._transport import QueryParams as QueryParams
from ._transport import _CallDeadlinePassed as _CallDeadlinePassed
from ._transport import _gateway_retry_allowed as _gateway_retry_allowed
from ._transport import _HeaderFetch, _send_batch_chunk, _send_with_status_retries
from ._transport import _is_read_only as _is_read_only
from ._transport import _next_page_url_on_request_origin as _next_page_url_on_request_origin
from ._transport import _request_was_never_sent as _request_was_never_sent
from ._transport import _retry_after_seconds as _retry_after_seconds
from ._transport import _retry_delay_seconds as _retry_delay_seconds
from ._transport import _retry_fits_before_deadline as _retry_fits_before_deadline
from ._transport import _safe_to_send_again as _safe_to_send_again
from ._transport import _send_request as _send_request
from ._transport import _timeout_within as _timeout_within
from ._transport import get_next_page_url as get_next_page_url
from .auth import APIAuth, auth_from_credentials_directory, auth_from_credentials_file, default_auth

# A single JSON value: the recursive union of everything `json.loads` can yield.
# Models real API payloads faithfully -- `null` (None), arrays of objects, and
# nested objects are all representable, which the former `PrimativeValue` /
# `IterableValue` split could not express (it allowed lists of scalars only, and
# no nulls). The container arms are the COVARIANT `Sequence` / `Mapping`, not
# `list` / `dict`: because `list`/`dict` are invariant, a concrete `list[str]` or
# `list[dict[...]]` (e.g. a payload built by a caller, or a `list[str]` variable
# assigned into an item) is NOT a `list[JsonValue]` and would fail to type-check;
# `Sequence`/`Mapping` accept them. Self-references are quoted forward refs; mypy
# resolves the recursive alias.
JsonValue: TypeAlias = Union[str, int, float, bool, Sequence['JsonValue'], Mapping[str, 'JsonValue'], None]

# One API object (a JSON object) and a list of them -- the shapes every endpoint
# method takes and returns. These stay the mutable, invariant `dict`/`list` (we
# build, extend, and index them internally); only the nested value arms above are
# the read-covariant `Sequence`/`Mapping`. Responses stay plain dicts, not custom
# model classes.
Item: TypeAlias = dict[str, JsonValue]
ItemList: TypeAlias = list[Item]

# The query filters `_build_params_string` renders and the `*_url` builders take. A value is one string, an
# int (`take`, `skip`; rendered with `str`, so a `bool` would arrive as `True`: pass `'true'`), a sequence of
# strings (the key is repeated once per element, `?well=a&well=b`, for the routes that take several values
# of one key), or `None` (the key is left out). Spelled with `Union`/`Optional` because a `TypeAlias`
# right-hand side is evaluated at runtime on Python 3.9.
QueryFilters: TypeAlias = Mapping[str, Union[str, int, Sequence[str], None]]

# The name the repeated-`well` builders used before `QueryFilters` (2026-11-20); kept as an alias of it
# because it is importable from this public module.
WellFilters: TypeAlias = QueryFilters

# The most repeated `well` (or `wellId`) values one request takes on the production, forecast-output and
# scenario model-assignment routes. Verified live 2026-11-20: 100 accepted, 101 refused with a 400.
# The `wells` filter of the scenario well-assignments DELETE and the econ-model unassign DELETE has the same
# limit (verified live 2026-11-21: 100 -> 204, 101 -> 400 `RequestStructureError`
# "`[object Object]` is not a valid ObjectId", 500 -> 431 at a 15.6k-character url).
WELL_FILTER_LIMIT = 100

# A job in one of these statuses has not finished (`APIBase._wait_for_job`). Seen live: shapefile and
# formations jobs go `pending` -> `running` -> `successful` (2026-11-21 and 2026-11-22).
RUNNING_JOB_STATUSES = frozenset({'pending', 'running'})
# The default wait of the shapefile and formations `wait_for_*` methods. Exports wait longer
# (`exports.EXPORT_WAIT_TIMEOUT_SECONDS`).
JOB_WAIT_TIMEOUT_SECONDS = 600.0
# The first pause between polls (the `poll_seconds` default). Each later pause is `JOB_POLL_GROWTH` times the one
# before, up to `JOB_POLL_MAX_SECONDS` (chosen 2026-12-14): a forecast export of 60-80 s took 30-40 polls at a
# fixed 2 s, about 11 this way, and a job that runs for minutes is read every 10 s instead of every 2 s.
JOB_POLL_SECONDS = 2.0
JOB_POLL_GROWTH = 1.5
JOB_POLL_MAX_SECONDS = 10.0

# Paging filters that a request split by `_filter_value_batches` cannot honour: each batch request would
# apply them on its own.
_PAGING_FILTER_KEYS = ('skip', 'cursor')

# The comparison orders `_keysort` is called with. Single-sourced here because the
# same mapping was previously spelled out at a dozen call sites across six modules
# with nothing keeping them in sync, and `_keysort`'s correctness argument depends
# on the exact positions (see `sort_by_key`).
#
# Wrapped in MappingProxyType, not merely annotated `Mapping`: an annotation is not a
# runtime guard, and these are now shared by 23 call sites across 7 modules, so one
# stray `SORT_ORDER['name'] = x` would corrupt every list endpoint at once. The proxy
# raises TypeError instead.
#
# Positions read: name/wellName first, then updatedAt, createdAt, and id last.
LIST_SORT_ORDER: Mapping[str, int] = MappingProxyType({'name': 0, 'id': 3, 'createdAt': 2, 'updatedAt': 1})

# Same shape, for the well endpoints whose display name field is `wellName`.
WELL_LIST_SORT_ORDER: Mapping[str, int] = MappingProxyType({'wellName': 0, 'id': 3, 'createdAt': 2, 'updatedAt': 1})


class WriteError(TypedDict, total=False):
    """One entry in a write response's `generalErrors` list."""

    name: str
    message: str
    location: str


class WriteResponse(TypedDict):
    """The 207 envelope every create/update endpoint (POST/PUT/PATCH) returns.

    `_post_items` / `_put_items` / `_patch_items` yield one of these per request
    chunk, so a write method returns `list[WriteResponse]` (usually one element).

    `results` stays the generic `Item`: the per-record shape varies by resource
    (its id key is `id`, `forecastId`, `wellId`, ...; productions add `date`/`well`,
    wells add `chosenID`/`dataSource`, etc.), so no single TypedDict fits it and a
    generic dict avoids forcing casts to read a resource's own id/fields.
    """

    successCount: int
    failedCount: int
    results: ItemList
    generalErrors: list[WriteError]


@dataclass(frozen=True)
class Page:
    """One page of a GET list route, as `APIBase.iter_pages_with_next_link` yields it.

    `items` is the parsed JSON list of the response (what `iter_pages` yields). `next_url` is the url the
    next request would be sent to: the `rel="next"` url of the response's `Link` header, on the scheme and
    host of the request (never the host the header names), or None when the server offered no next page.
    `frozen` blocks reassigning a field; `items` is a list, so a `Page` is not hashable.
    """

    items: ItemList
    next_url: Optional[str]


def _error_body(response: Optional[Response]) -> Optional[dict[str, Any]]:
    """The JSON object of an error response's body, or None when there is no response, the body is not JSON, or
    its JSON is not an object. The one parse of an error body: `typecurves._error_name` reads its `name`, and
    `econ_runs` its `name`, `code` and `message`."""
    if response is None:
        return None
    try:
        payload: object = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _drop_params_already_in_url(url: str, params: Optional[QueryParams]) -> Optional[QueryParams]:
    """Strip keys from `params` that the `url` already carries in its query string.

    Query parameters reach a request through two independent channels: the `filters`
    a caller hands a `*_url(...)` builder, which `_build_params_string` bakes into the
    url, and the `params` mapping the api method supplies (in practice `take`, plus
    `concurrency` on the econ-run monthly-export routes). `requests` APPENDS `params`
    to an existing query rather
    than merging, so a caller-supplied `take` produced `?take=50&take=200` and the API
    rejected the pair outright (`TypeError: `50,200` is not a valid number`) instead of
    honouring either value.

    The url wins, so an explicit filter overrides the method's default page size.
    """
    if not params:
        return params

    # `keep_blank_values` is load-bearing: without it a valueless `?take=` would not
    # register as present and the duplicate-key bug returns for that spelling.
    existing = {key for key, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)}

    return {key: value for key, value in params.items() if key not in existing}


class APIBase:
    API_BASE_URL = 'https://api.combocurve.com/v1'
    API_BASE_URL_V2 = 'https://api.combocurve.com/v2'  # async export and type-curve routes are the /v2 routes
    REFERENCE_WELLHEADER = config.REFERENCE_WELLHEADER
    WELLHEADER_COLUMNS: ClassVar[dict[str, str]] = {
        header_key.lower(): header_key for header_key in config.REFERENCE_WELLHEADER
    }
    ECON_MODELS = config.ECON_MODELS

    def __init__(self, auth: Optional[APIAuth] = None) -> None:
        """
        With no `auth`, read the credentials in `~/.combocurve`: the files of the unzipped ComboCurve
        credential download (`api-key.txt` with `api-credentials.json` or
        `api-service-account-key.json`), else the deprecated `combocurve.json` + `cc-api.config.json`.
        """
        self.auth: APIAuth = auth if auth is not None else default_auth()
        self._auth_lock = threading.Lock()

    @classmethod
    def from_credentials_directory(cls, directory: Union[str, Path]) -> Self:
        """
        Read the credentials from an unzipped ComboCurve credential download in `directory`: either
        type (OAuth `api-credentials.json` or legacy `api-service-account-key.json`) with
        `api-key.txt`, at the top of `directory` or in the ZIP's `combocurve/` folder.
        """
        return cls(auth=auth_from_credentials_directory(directory))

    @classmethod
    def from_alternate_config(
        cls, combocurve_json_path: Union[str, Path], cc_api_config_json_path: Union[str, Path]
    ) -> Self:
        """
        Deprecated; removed in a 3.x release, not before 2027-01-31. Use `from_credentials_directory`.
        `combocurve_json_path` may hold either credential type; its `type` field selects the auth.
        """
        warn_deprecated(
            'from_alternate_config is deprecated and is removed in a 3.x release, not before 2027-01-31; '
            'use from_credentials_directory with the directory of the unzipped ComboCurve credential download.'
        )
        api_key = config.Configuration.from_file(cc_api_config_json_path).apikey
        return cls(auth=auth_from_credentials_file(combocurve_json_path, api_key))

    def __getstate__(self) -> dict[str, Any]:
        """Pickle / deepcopy state without `_auth_lock`: a lock cannot be pickled, and a copy needs its own."""
        state = dict(self.__dict__)
        state.pop('_auth_lock', None)
        return state

    def __setstate__(self, state: dict[str, Any]) -> None:
        """Restore pickled state and give the copy a new `_auth_lock`."""
        self.__dict__.update(state)
        self._auth_lock = threading.Lock()

    def _auth_headers(self) -> dict[str, str]:
        """Auth headers for one request, fetched under a lock.

        `ComboCurveAuth.get_auth_headers` refreshes an expired token IN PLACE, and two
        threads refreshing at once is undefined. Every header fetch goes through here so it
        is serialised; the lock is held only for that fetch, never across the
        HTTP request itself. `aries pull` fans GETs across a thread pool, so several threads
        can hit an expired token in the same instant -- without this they refresh concurrently.
        The batched-write workers (`_send_one_chunk`) fetch through here per request too.
        """
        with self._auth_lock:
            return dict(self.auth.get_auth_headers())

    def _extract_json(self, response: requests.Response) -> ItemList:
        """
        Ensure returned JSON is a list of objects
        """
        json_ = response.json()
        if isinstance(json_, dict):
            json_ = [json_]
        elif not isinstance(json_, list):
            json_ = list(json_)

        return json_

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        params: Optional[QueryParams] = None,
        json_body: Any = None,
        auth_headers: Optional[Callable[[], Mapping[str, str]]] = None,
    ) -> Response:
        """Issue a single HTTP request, refreshing auth headers each attempt and
        retrying transient failures. `auth_headers` replaces `self._auth_headers` as the header source (a
        `_transport._HeaderFetch` around it, so the caller can tell a header-fetch failure from a send failure).

        Retries HTTP 429 (waiting `Retry-After` or the default quota pause) and, for a
        GET or HEAD, transient gateway errors 502/503/504 (exponential backoff), for up to
        `_MAX_REQUEST_RETRIES` retries. Any other response (success or a
        non-transient error) is returned immediately for the caller to handle
        (e.g. `raise_for_status`). The status retries are `_transport._send_with_status_retries`;
        a connection failure is handled one level down, in `_transport._send_request` (timeout,
        and a second send only when it cannot write twice).

        Every verb funnels through here EXCEPT the batched-write path (`_send_one_chunk` ->
        `_transport._send_batch_chunk` calls `_send_request` directly and carries its own status
        retry loop), so this is also
        where `params` is reconciled against a query string already present on
        `url` -- see `_drop_params_already_in_url`. The batch path passes no `params`,
        so it has nothing to reconcile today; a future change that adds one there would
        NOT be covered by this.
        """
        params = _drop_params_already_in_url(url, params)
        return _send_with_status_retries(
            method, url, auth_headers or self._auth_headers, params=params, json_body=json_body
        )

    def _request_items_pages(self, method: str, url: str, params: Optional[QueryParams] = None) -> Iterator[Response]:
        """
        Generic method for dispatching GET requests for the given `url` yielding
        response of each page. The loop is `_request_pages_with_next_url`; this drops the next url.
        """
        for response, _next_page_url in self._request_pages_with_next_url(method, url, params):
            yield response

    def _request_pages_with_next_url(
        self, method: str, url: str, params: Optional[QueryParams] = None
    ) -> Iterator[tuple[Response, Optional[str]]]:
        """Yield each page's response with the url of the next page (None on the last page).

        The `Link` follower for requests without a body (`_request_items_pages_chunks` follows it for a chunked
        write): the next url is `_next_page_url_on_request_origin` of the response, and the next request is
        sent to it only when the caller reads the next pair. `params` go to the first request only; the next url
        carries the query string.
        """
        # keep fetching while there are more records to be returned
        while True:
            response = self._request_with_retry(method, url, params=params)
            try:
                response.raise_for_status()
            except Exception as e:
                print(f'\nException occured during request:\nURL: {url}\nParams: {params}\n')
                raise e

            next_page_url: Optional[str] = _next_page_url_on_request_origin(response.headers, url)
            yield response, next_page_url

            if next_page_url is None:
                # no more pages to process
                break
            url = next_page_url
            params = None

    def _request_items_pages_chunks(
        self,
        method: str,
        url: str,
        data: ItemList,
        chunksize: Optional[int] = None,
        params: Optional[QueryParams] = None,
        *,
        header_fetch: Optional[_HeaderFetch] = None,
    ) -> Iterator[Response]:
        """
        Generic method for dispatching POST/PATCH/PUT/DELETE requests for the given
        `url` yielding response of each page. Every DELETE helper sends through here, so a delete url built
        from a blank id is refused here (`_refuse_delete_of_a_blank_id`), before the first request.

        Refused with `ValueError` before any request: an empty `data`, except on a DELETE with no `chunksize`
        (a POST, PUT or PATCH with none went out with no body, and a `chunksize` with none sent nothing and
        returned no envelope, as if the write had happened; a route that takes no body, such as
        `post_econ_run_monthly_export`, sends through `_send_for_item` instead), and a `chunksize` below 1. A
        DELETE with an empty `data` and no `chunksize` is one request with no body. A `data` longer than
        `chunksize` goes as several requests in order, one response each. If a later request fails, the earlier
        ones stay applied, and the error raised is a `PartialWriteError` of the type that was raised (an
        `HTTPError` stays an `HTTPError`): it carries the earlier responses and envelopes, `records_applied`
        (resume at `data[records_applied:]`) and whether the failed request may have been applied. A request's
        records count in `records_applied` once its first page answered with a success status; a request whose
        later `Link` page fails is still counted. A failure before any response was received raises the plain
        error; a caller that must tell an auth-header failure from a send failure there passes its own
        `header_fetch` (a `_transport._HeaderFetch` around `self._auth_headers`) and reads its `failed`.
        """
        is_delete = method.lower() == 'delete'
        if is_delete:
            self._refuse_delete_of_a_blank_id(url)
        if chunksize is not None and chunksize < 1:
            raise ValueError(f'chunksize must be at least 1, not {chunksize}')
        if not data and (not is_delete or chunksize is not None):
            raise ValueError(f'data must hold at least one record: a {method.upper()} of none writes nothing')
        if not data:
            # A DELETE whose filters are all in the url: one request with no body.
            yield from self._request_items_pages(method, url, params=params)
            return
        if chunksize is None:
            chunksize = len(data)

        # What the requests so far applied, for the `PartialWriteError` of a later failure.
        responses_received: list[Response] = []
        records_applied = 0
        if header_fetch is None:
            header_fetch = _HeaderFetch(self._auth_headers)
        for chunk in chunked(data, chunksize):
            # Page-following rebinds a LOCAL copy: `url` itself must survive the chunk
            # loop unchanged, or chunk N+1 posts to chunk N's next-page url -- which
            # already carries that page's `skip`/`take`. That leak used to surface as a
            # duplicate `take` the API rejected outright; `_drop_params_already_in_url`
            # would now reconcile it silently, so the wrong-url write has to be
            # prevented here rather than caught downstream.
            chunk_url = url
            params_ = params
            chunk_counted = False
            while True:
                try:
                    response = self._request_with_retry(
                        method, chunk_url, params=params_, json_body=chunk, auth_headers=header_fetch
                    )
                    try:
                        response.raise_for_status()
                    except Exception as e:
                        print(f'\nException occured during request:\nURL: {chunk_url}\n')
                        raise e
                except Exception as error:
                    if not responses_received:
                        raise
                    raise self._partial_write_error(
                        error,
                        method,
                        responses_received,
                        records_applied,
                        len(data),
                        failed_before_send=header_fetch.failed,
                    ) from error
                if not chunk_counted:
                    records_applied += len(chunk)
                    chunk_counted = True
                responses_received.append(response)

                yield response

                next_page_url: Optional[str] = _next_page_url_on_request_origin(response.headers, chunk_url)
                if next_page_url is None:
                    # no more pages to process
                    break
                else:
                    chunk_url = next_page_url

                params_ = None

    def _partial_write_error(
        self,
        error: Exception,
        method: str,
        responses_received: list[Response],
        records_applied: int,
        records_total: int,
        *,
        failed_before_send: bool = False,
    ) -> PartialWriteError:
        """`error`, raised by a later request of a split write, as a `PartialWriteError` that carries what the
        earlier requests got back. The failed request may have been applied after a 5xx on a write, a write
        whose connection failed after it was sent, or any other error on a write (conservative: when it came is
        not known); not after a 4xx, a request that was never sent, an error of the auth-header fetch
        (`failed_before_send`: the fetch comes before the send, and an earlier attempt of the request can only
        have been a refused 429, as in the batched path), or on a read-only method."""
        if _is_read_only(method) or failed_before_send:
            may_have_applied = False
        elif isinstance(error, requests.HTTPError):
            status = error.response.status_code if error.response is not None else 0
            may_have_applied = status >= 500
        elif isinstance(error, requests.RequestException):
            may_have_applied = not _request_was_never_sent(error)
        else:
            may_have_applied = True
        envelopes: ItemList = []
        for response in responses_received:
            try:
                envelopes.extend(self._extract_json(response))
            except (ValueError, TypeError):
                continue  # a body that is not JSON; the raw response is in `responses`
        return partial_write_error(
            error,
            responses=list(responses_received),
            envelopes=envelopes,
            records_applied=records_applied,
            records_total=records_total,
            failed_request_may_have_applied=may_have_applied,
        )

    def _send_one_chunk(
        self,
        method: str,
        url: str,
        chunk_spec: ChunkSpec,
        rate_limit: _RateLimitState,
    ) -> BatchChunk:
        """Send one batch chunk with transient-failure retries; parse its 207 body.

        Runs on a worker thread. Auth headers are fetched through `_auth_headers` for every attempt.
        The retry policy (429 pauses shared through `rate_limit`, gateway statuses for read-only methods
        only, `may_have_applied` on a write that may have reached the server, the call deadline) is
        `_transport._send_batch_chunk`'s.
        """
        return _send_batch_chunk(method, url, self._auth_headers, chunk_spec, rate_limit)

    def _request_batched(
        self,
        method: str,
        url: str,
        data: ItemList,
        *,
        chunksize: int,
        max_workers: int = 10,
        on_progress: Optional[Callable[[BatchChunk], None]] = None,
    ) -> BatchWriteResult:
        """Send `data` to `url` in parallel chunks, returning the stitched 207 envelope. An empty `data`, or a
        `chunksize` or `max_workers` below 1, is refused with `ValueError` before any request (each sent nothing
        and reported a clean write).

        Each chunk is one `method` request of up to `chunksize` records, sent
        across a `max_workers` thread pool with coordinated 429 backoff. Unlike
        `_post_items` / `_put_items` (which flatten to `ItemList`), this preserves
        per-record success/failure: ``BatchWriteResult.results[i]`` corresponds to
        ``data[i]`` (results are stitched back into input order across chunks).
        ``on_progress``, if given, is invoked once per completed chunk from the
        calling thread. If it raises, every chunk is still sent and reported to it, and
        `BatchProgressCallbackError` is raised at the end with the whole `result` (the first
        callback exception is its `__cause__`): the records were written either way.

        Auth headers are fetched per request through `_auth_headers`, whose lock keeps
        the workers from refreshing the token concurrently. A chunk that failed with
        `may_have_applied=True` must not be sent again before checking the server. No
        `Exception` in a worker loses the batch: `_transport._send_batch_chunk` turns each
        into a whole-chunk failure, and an exception that still leaves a worker is recorded
        here as one with `may_have_applied=True` for a write. `KeyboardInterrupt` and
        `SystemExit` propagate.
        """
        if chunksize < 1 or max_workers < 1:
            raise ValueError(f'chunksize and max_workers must each be at least 1, not {chunksize} and {max_workers}')
        if not data:
            raise ValueError(f'data must hold at least one record: a batched {method.upper()} of none writes nothing')
        chunk_specs: list[ChunkSpec] = []
        offset = 0
        for index, chunk in enumerate(chunked(data, chunksize)):
            records: ItemList = list(chunk)
            chunk_specs.append(ChunkSpec(index=index, offset=offset, records=records))
            offset += len(records)

        rate_limit = _RateLimitState(pause_seconds=_RATE_LIMIT_DEFAULT_PAUSE_SECONDS)
        completed: list[BatchChunk] = []
        callback_error: Optional[Exception] = None

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            spec_of_future = {
                executor.submit(self._send_one_chunk, method, url, chunk_spec, rate_limit): chunk_spec
                for chunk_spec in chunk_specs
            }
            for future in as_completed(spec_of_future):
                try:
                    chunk_result = future.result()
                except Exception as error:
                    # `_send_batch_chunk` catches every `Exception`; this is the second line, for one raised
                    # outside it. When it came is unknown, so a write may have been applied.
                    chunk_result = _whole_chunk_failure(
                        spec_of_future[future],
                        http_status=0,
                        error_message=f'worker raised ({type(error).__name__}): {error}',
                        may_have_applied=not _is_read_only(method),
                    )
                completed.append(chunk_result)
                if on_progress is not None:
                    try:
                        on_progress(chunk_result)
                    except Exception as error:
                        callback_error = callback_error or error

        completed.sort(key=lambda c: c.index)

        results: ItemList = []
        general_errors: ItemList = []
        success_count = 0
        failed_count = 0
        for chunk_result in completed:
            results.extend(chunk_result.results)
            general_errors.extend(chunk_result.general_errors)
            success_count += chunk_result.success_count
            failed_count += chunk_result.failed_count

        result = BatchWriteResult(
            success_count=success_count,
            failed_count=failed_count,
            results=results,
            general_errors=general_errors,
            chunks=completed,
        )
        if callback_error is not None:
            raise BatchProgressCallbackError(result) from callback_error
        return result

    # Provenance: verified live 2026-09-29: `take` does not change the `X-Query-Count` total, and a filter that matches
    # nothing gives 0.
    def _count_items(self, url: str, method: str = 'head') -> int:
        """Send a HEAD request to `url` and return its `X-Query-Count` header as an int.

        Every list route has a HEAD twin that returns no body, only the total number of
        documents matching the url's filters. `take` does not change it, and a filter that
        matches nothing gives 0. A response without the header raises instead of reading as 0,
        so "could not count" never looks like "counted nothing".

        `method='get'` sends a GET instead, for the `.../head` sub-routes that formations and
        shapefiles publish for clients that cannot send HEAD: same header, no body, same
        contract. A keyword rather than a second method, so the header contract is in one place.
        """
        response = self._request_with_retry(method, url)
        response.raise_for_status()
        count = response.headers.get('X-Query-Count')
        if count is None:
            raise ValueError(f'{method.upper()} {url} returned no X-Query-Count header')

        return int(count)

    def _send_for_item(self, method: str, url: str, body: Optional[Union[Item, Sequence[str]]] = None) -> Item:
        """Send one request with a single-object (or id-list) JSON body, or none, and return the single-object response.

        For the routes whose body and answer are one object, not the list that `_post_items` and the
        other list helpers chunk and page: one `_request_with_retry` call, `raise_for_status`, then the
        object of the body. No next page is followed. What a success body gives:

        - a JSON object: that object;
        - a JSON list: its first element when that is an object, else `{}` (an empty list included);
        - any other JSON value (a number, a string, a boolean, null): `{}`;
        - an empty body (empty or only whitespace, a 204 included): `{}` on a write, `ValueError` on a GET or HEAD;
        - a body that is not JSON: `{}` on a write (POST, PUT, PATCH, DELETE), `ValueError` on a GET or HEAD.

        A write that answered with a success status went through, so raising afterwards would report a write that
        was applied as failed; a read has applied nothing, so a body that holds no object (empty or unreadable) is
        an error, not an empty object.
        """
        if method.lower() == 'delete':
            self._refuse_delete_of_a_blank_id(url)
        response = self._request_with_retry(method, url, json_body=body)
        response.raise_for_status()
        if not response.text.strip():
            if _is_read_only(method):
                raise ValueError(
                    f'{method.upper()} {url} answered {response.status_code} with an empty body; '
                    'a read must return an object'
                )
            return {}
        try:
            decoded: Any = response.json()
        except ValueError:
            if _is_read_only(method):
                raise
            return {}
        if isinstance(decoded, dict):
            return decoded
        if isinstance(decoded, list) and decoded and isinstance(decoded[0], dict):
            first: Item = decoded[0]
            return first
        return {}

    @staticmethod
    def _wait_for_job(
        read_job: Callable[[], Item], timeout_seconds: float, poll_seconds: float, description: str
    ) -> Item:
        """Call `read_job` until the job's `status` is not in `RUNNING_JOB_STATUSES` (`pending`, `running`),
        and return the last job read; the caller checks its `status`.

        The first pause is `poll_seconds`; each next one is `JOB_POLL_GROWTH` times longer, up to
        `JOB_POLL_MAX_SECONDS` (or `poll_seconds`, when that is longer). A pause that would end after
        `timeout_seconds` (counted with `time.monotonic` from this call) is cut to end at it, so the last
        poll comes at the timeout; when no time is left after a poll, `TimeoutError` is raised, with
        `description` naming the job (`'shapefile job <id>'`). A job read with no `status` (absent or null)
        raises `ValueError` naming `description` and the keys it has: a missing status is not a finished
        job. Sleeps with `time.sleep`, which tests patch.
        """
        deadline = time.monotonic() + timeout_seconds
        longest_pause = max(JOB_POLL_MAX_SECONDS, poll_seconds)
        pause_seconds = poll_seconds
        while True:
            job = read_job()
            if job.get('status') is None:
                raise ValueError(f'{description} was read with no status; its keys are {sorted(job)}')
            if job.get('status') not in RUNNING_JOB_STATUSES:
                return job
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f'{description} is still {job.get("status")!r} after {timeout_seconds} seconds')
            time.sleep(min(pause_seconds, remaining))
            pause_seconds = min(pause_seconds * JOB_POLL_GROWTH, longest_pause)

    def _get_responses_iterator(self, url: str, params: Optional[QueryParams] = None) -> Iterator[Response]:
        """
        Generic method for dispatching GET requests for the given `url`
        strictly returning a generator of requests.Response
        """
        yield from self._request_items_pages('get', url, params)

    def _get_responses(self, url: str, params: Optional[QueryParams] = None) -> list[Response]:
        """
        Generic method for dispatching GET requests for the given `url`
        strictly returning a list of requests.Response
        """
        return list(self._request_items_pages('get', url, params))

    def _get_items_iterator(self, url: str, params: Optional[QueryParams] = None) -> Iterator[ItemList]:
        """
        Deprecated; removed in a 3.x release, not before 2027-01-31. Use `iter_pages`.

        The same generator as the public `iter_pages`, which holds the code and the documentation. The
        `DeprecationWarning` comes on the first read, not at the call: the generator stays lazy, and a
        generator that is never read neither warns nor sends a request.
        """
        warn_deprecated(
            '_get_items_iterator is deprecated and is removed in a 3.x release, not before 2027-01-31; '
            'use iter_pages, which yields the same pages.'
        )
        yield from self.iter_pages(url, params)

    def iter_pages(self, url: str, params: Optional[QueryParams] = None) -> Iterator[ItemList]:
        """
        Yield one page of a GET list route at a time: the parsed JSON list of each response, so a
        caller can stop early and bound its memory or bytes while it reads.

        Next pages are followed through the `Link` response header, with the scheme and host of the
        request (never the host the header names), and with the same retries and timeouts as every
        other GET. Pages come in ComboCurve's order and are not sorted: the `get_*` list methods sort
        their combined result with `_keysort`, and this iterator does not.

        Pass the `url` from a public `get_*_url` builder and a `take` page size, in the url or in
        `params`. A `take` above the route's maximum is answered with 400. Maximums to use (the
        module `GET_LIMIT*` constants): 200 for most list routes (projects, scenarios, forecasts,
        econ runs, econ models, embedded lookup tables, formations, shapefiles); wells 1,000;
        forecast wells 1,000; forecast outputs for ARIES 1,000; type-curve list 2,500 (type-curve
        volumes 2,500, type-curve wells 1,000); scenario model assignments and well incrementals 500;
        production-taxes models 5,000; econ-run monthly exports 2,000; monthly econ results 1,000;
        users and roles 25; directional surveys 100; production 20,000. Read the constant in the
        module that builds the route; this list can go stale.

        The generator is lazy: no request is sent until the first page is read, and a caller that
        stops reading stops the requests, so a request is sent only for the pages consumed.

        `params` goes to `requests` apart from the query string of `url`. A key in both is sent once:
        the url wins (see `_drop_params_already_in_url`).

        A `Link` header that cannot be parsed as a url raises `ValueError` before that page is yielded:
        the next url is read from the response before the page is handed out, and a bad one is not
        treated as the last page.

        To learn whether the server offered a next page without requesting it, use
        `iter_pages_with_next_link`, which yields the same pages with their next url.
        """
        for page in self.iter_pages_with_next_link(url, params):
            yield page.items

    def iter_pages_with_next_link(self, url: str, params: Optional[QueryParams] = None) -> Iterator[Page]:
        """
        Yield one page of a GET list route at a time as a `Page`: `items`, the parsed JSON list of the
        response (what `iter_pages` yields), and `next_url`, the url the next request would be sent to,
        or None when the response carried no `Link` header with `rel="next"`.

        A caller that reads one page can tell whether the server offered a next page without sending
        the next request: the next request is sent only when the next page is read. `next_url` is the
        `Link` url's path and query on the scheme and host of the request, never the host the header
        names (the OAuth backend names its internal host, which answers 401), so it is the url this
        iterator requests next. A `Page` whose `next_url` is None is the last one.

        Everything else is `iter_pages`: lazy, ComboCurve's order (unsorted), the same retries and
        timeouts, `params` sent with the first request only (a key also in the url's query is sent
        once: the url wins), and `requests.HTTPError` raised on an HTTP error status. Pass the `url`
        from a public `get_*_url` builder and a `take` page size; `iter_pages` lists the route
        maximums.

        Example:
            page = next(api.iter_pages_with_next_link(api.get_projects_url(), {'take': 2}))

        Example response (`page`):
            Page(
                items=[
                    {"createdAt": "2020-01-01", "id": "5e272d38b78910dd2a1bd691", "name": "Example",
                     "updatedAt": "2020-01-01"},
                    {"createdAt": "2020-01-02", "id": "5e272d38b78910dd2a1bd692", "name": "Example 2",
                     "updatedAt": "2020-01-02"}
                ],
                next_url="https://api.combocurve.com/v1/projects?take=2&skip=2"
            )
        """
        for response, next_page_url in self._request_pages_with_next_url('get', url, params):
            yield Page(items=self._extract_json(response), next_url=next_page_url)

    def _get_items(self, url: str, params: Optional[QueryParams] = None) -> ItemList:
        """
        Generic method for dispatching GET requests for the given `url`
        strictly returning JSON of type: list of objects
        """
        items: ItemList = []
        for response in self._request_items_pages('get', url, params):
            items.extend(self._extract_json(response))

        return items

    def _post_responses_iterator(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> Iterator[Response]:
        """
        Generic method for dispatching POST requests for the given `url`
        strictly returning a generator of requests.Response
        """
        yield from self._request_items_pages_chunks('post', url, data, chunksize)

    def _post_responses(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> list[Response]:
        """
        Generic method for dispatching POST requests for the given `url`
        strictly returning a list of requests.Response
        """
        return list(self._request_items_pages_chunks('post', url, data, chunksize))

    def _post_items_iterator(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> Iterator[ItemList]:
        """
        Generic method for dispatching POST requests for the given `url`
        strictly returning a generator of JSON of type: list of objects
        """
        for response in self._request_items_pages_chunks('post', url, data, chunksize):
            yield self._extract_json(response)

    def _post_items(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> ItemList:
        """
        Generic method for dispatching POST requests for the given `url`
        strictly returning JSON of type: list of objects
        """
        items: ItemList = []
        for response in self._request_items_pages_chunks('post', url, data, chunksize):
            items.extend(self._extract_json(response))

        return items

    def _patch_responses_iterator(
        self, url: str, data: ItemList, chunksize: Optional[int] = None
    ) -> Iterator[Response]:
        """
        Generic method for dispatching PATCH requests for the given `url`
        strictly returning a generator of requests.Response
        """
        yield from self._request_items_pages_chunks('patch', url, data, chunksize)

    def _patch_responses(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> list[Response]:
        """
        Generic method for dispatching PATCH requests for the given `url`
        strictly returning a list of requests.Response
        """
        return list(self._request_items_pages_chunks('patch', url, data, chunksize))

    def _patch_items_iterator(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> Iterator[ItemList]:
        """
        Generic method for dispatching PATCH requests for the given `url`
        strictly returning a generator of JSON of type: list of objects
        """
        for response in self._request_items_pages_chunks('patch', url, data, chunksize):
            yield self._extract_json(response)

    def _patch_items(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> ItemList:
        """
        Generic method for dispatching PATCH requests for the given `url`
        strictly returning JSON of type: list of objects
        """
        items: ItemList = []
        for response in self._request_items_pages_chunks('patch', url, data, chunksize):
            items.extend(self._extract_json(response))

        return items

    def _put_responses_iterator(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> Iterator[Response]:
        """
        Generic method for dispatching PUT requests for the given `url`
        strictly returning a generator of requests.Response
        """
        yield from self._request_items_pages_chunks('put', url, data, chunksize)

    def _put_responses(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> list[Response]:
        """
        Generic method for dispatching PUT requests for the given `url`
        strictly returning a list of requests.Response
        """
        return list(self._request_items_pages_chunks('put', url, data, chunksize))

    def _put_items_iterator(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> Iterator[ItemList]:
        """
        Generic method for dispatching PUT requests for the given `url`
        strictly returning a generator of JSON of type: list of objects
        """
        for response in self._request_items_pages_chunks('put', url, data, chunksize):
            yield self._extract_json(response)

    def _put_items(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> ItemList:
        """
        Generic method for dispatching PUT requests for the given `url`
        strictly returning JSON of type: list of objects
        """
        items: ItemList = []
        for response in self._request_items_pages_chunks('put', url, data, chunksize):
            items.extend(self._extract_json(response))

        return items

    def _delete_responses_iterator(
        self, url: str, data: ItemList, chunksize: Optional[int] = None
    ) -> Iterator[Response]:
        """
        Generic method for dispatching DELETE requests for the given `url`
        strictly returning a generator of requests.Response
        """
        yield from self._request_items_pages_chunks('delete', url, data, chunksize)

    @staticmethod
    def _refuse_delete_of_a_blank_id(url: str) -> None:
        """Refuse a DELETE whose url path has a blank segment (empty or spaces, as a trailing `/` or a `//`) or a
        `.` / `..` segment: a url built from a blank id. A trailing blank id would reach the collection url, an
        unfiltered delete if the server reads it as the collection route; `requests` collapses `.` and `..`
        into the same. No delete route of the API has such a segment."""
        segments = urlsplit(url).path.split('/')[1:]
        if any(APIBase._is_blank(segment) or segment.strip() in ('.', '..') for segment in segments):
            raise ValueError(f'the delete url {url!r} names no id: an id is blank')

    def _delete_responses(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> list[Response]:
        """
        Generic method for dispatching DELETE requests for the given `url`
        strictly returning a list of requests.Response. A url built from a blank id is refused
        (`_refuse_delete_of_a_blank_id`, in `_request_items_pages_chunks`).
        """
        return list(self._request_items_pages_chunks('delete', url, data, chunksize))

    def _delete_items_iterator(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> Iterator[ItemList]:
        """
        Generic method for dispatching DELETE requests for the given `url`
        strictly returning a generator of JSON of type: list of objects
        """
        for response in self._request_items_pages_chunks('delete', url, data, chunksize):
            yield self._extract_json(response)

    def _delete_items(self, url: str, data: ItemList, chunksize: Optional[int] = None) -> ItemList:
        """
        Generic method for dispatching DELETE requests for the given `url`
        strictly returning JSON of type: list of objects
        """
        items: ItemList = []
        for response in self._request_items_pages_chunks('delete', url, data, chunksize):
            items.extend(self._extract_json(response))

        return items

    def _delete_headers(self, url: str, data: Optional[ItemList] = None) -> CaseInsensitiveDict[str]:
        """
        DELETE `url`, with `data` as the body when given, and return the headers of its one response.
        A delete by id sends no body.
        """
        responses = self._delete_responses(url, [] if data is None else data)
        return responses[0].headers

    @staticmethod
    def _require_records(data: ItemList, noun: str) -> None:
        """
        Refuse empty `data` before any request, with `noun` in the message. A POST, PUT or PATCH through
        `_request_items_pages_chunks` is refused there already (and `_request_batched` refuses its own); the
        callers are `_records_from` (an array body given as one record or an iterable, so a one-shot iterable is
        refused with its `noun`), the assignment DELETE checks (`_assignment_requests._require_assignment_delete`:
        an empty DELETE body goes with no body), a `_send_for_item` body (`patch_production_comment_types`), and
        the v1 type-curve writes (`type_curves_v1_compatibility`, which read the type curves before writing).
        """
        if not data:
            raise ValueError(f'data must hold at least one {noun}')

    @staticmethod
    def _records_from(data: Union[Item, ItemList], noun: str) -> ItemList:
        """
        Return `data` as a list of records for a route whose body is an array: a single record (a `dict`)
        becomes a one-item list, and any other iterable is materialised with `list()`, so a one-shot
        iterable is read once. An empty result is refused by `_require_records`, with `noun` in the message.
        """
        records = [data] if isinstance(data, dict) else list(data)
        APIBase._require_records(records, noun)
        return records

    @staticmethod
    def _econ_model_entry_in_any_form(econ_name: str) -> Optional[config.EconModelEntry]:
        """The `ECON_MODELS` entry that `econ_name` names in any of its forms (the PascalCase `econModelType`, the
        camelCase `qualifier` or the kebab `route`), matched without case, or None when no entry has that name.
        No two entries share a form (`tests/test_econ_model_route_lookup.py`), so the match is unique."""
        folded = econ_name.casefold()
        for model in APIBase.ECON_MODELS:
            forms = (model['econModelType'], model['qualifier'], model['route'] or '')
            if any(form and form.casefold() == folded for form in forms):
                return model
        return None

    @staticmethod
    def _econ_model_entry(econ_model_type: str) -> config.EconModelEntry:
        """The `ECON_MODELS` entry that `econ_model_type` names in any form (`_econ_model_entry_in_any_form`:
        `FluidModel`, `fluidModel` and `fluid-models` all resolve), for a type with a route. A type that is not in
        `econModels.json`, or has no route (Forecast, Network, PSeries, Schedule), raises `AssertionError` (the
        type the url builders have always raised; raised explicitly so that `python -O` cannot skip it and build a
        url with `None` in it). Read the route through `_econ_model_route`."""
        model = APIBase._econ_model_entry_in_any_form(econ_model_type)
        if model is None or model['route'] is None:
            raise AssertionError(f'Invalid econ model type: {econ_model_type}')
        return model

    # Provenance: the FluidModel `InvalidEconName: fluidmodel` was verified live 2026-07; the kebab `route` resolved
    # for all 16 assignable types.
    @staticmethod
    def _econ_model_route(econ_model_type: str) -> str:
        """The one econModelType -> url path segment lookup, for the project and company CRUD routes and the
        assignment route alike. The segment is the KEBAB `route` of `econModels.json` (`fluid-models`), NOT the
        PascalCase `econModelType` (`FluidModel`): the server tolerates PascalCase for most types by coincidental
        normalization, but rejects it for FluidModel (`InvalidEconName: fluidmodel`). See the name-form table in
        CLAUDE.md."""
        route = APIBase._econ_model_entry(econ_model_type)['route']
        if route is None:
            raise AssertionError(f'Invalid econ model type: {econ_model_type}')
        return route

    @staticmethod
    def _qualifier_econ_name(econ_name: str, *, require_qualifiers: bool = True) -> str:
        """The camelCase `qualifier` form of `econModels.json` for `econ_name`, in any form the entry lookup
        resolves (`_econ_model_entry_in_any_form`: PascalCase, camelCase or kebab, without case), for the `econName`
        filter of a qualifier read (the camelCase surface of the name-form table in CLAUDE.md).

        A name with no entry raises `ValueError` listing the names that have qualifiers: leaving the filter out
        would read every qualifier of the scenario. With `require_qualifiers` (the regular scenario route, which was
        probed), an entry with `hasQualifiers: false` raises `ValueError` too; without it (the inventory-scenario
        route, never probed), every known type is sent."""
        model = APIBase._econ_model_entry_in_any_form(econ_name)
        names = ', '.join(entry['qualifier'] for entry in APIBase.ECON_MODELS if entry['hasQualifiers'])
        if model is None:
            raise ValueError(
                f'econ_name {econ_name!r} is not an econ model name; pass one of {names}, or None to read all'
            )
        if require_qualifiers and not model['hasQualifiers']:
            raise ValueError(f'econ_name {econ_name!r} has no qualifiers; pass one of {names}, or None to read all')
        return model['qualifier']

    @staticmethod
    def _is_blank(value: object) -> bool:
        """The one blank-id rule: True for `None`, for a value that is not equal to itself (a float NaN or pandas
        `NaT`, the missing cell of a pandas or numpy table; their text `'nan'` / `'NaT'` names nothing, and `NaT`
        is a `datetime`), for an empty container, and for a value whose text (`str()` of a value that is not a
        `str`) is empty or only whitespace. Every id, name and filter check calls this, so `' '` is blank
        everywhere and `0` is not. A blank value is refused, never dropped: a route may read a blank or absent
        filter as no filter and act on more than the caller meant. The self-inequality test needs no pandas
        import; a value whose `!=` raises or gives no single truth value (a numpy array) is not blank by it."""
        if value is None:
            return True
        try:
            if bool(value != value):
                return True
        except (TypeError, ValueError):
            pass
        if isinstance(value, (list, tuple, set, frozenset, dict)):
            return not value
        return not APIBase._as_text(value).strip()

    @staticmethod
    def _as_text(value: object) -> str:
        """`value` as the text that goes into the url: a `str` as it is, an integral number (`_as_integer`) as the
        digits of its `int` (`str(int(value))`, whatever its own `str()` is), any other value as its `str()` (a
        `datetime.date` as `2024-01-31`), as `_build_params_string` renders it. The callers check the type first:
        an id is a `str` or an integral number (`_require_id_type`), a name a `str`, a date a `str` or a
        `datetime.date`."""
        if isinstance(value, str):
            return value
        integer = APIBase._as_integer(value)
        return str(value) if integer is None else str(integer)

    @staticmethod
    def _as_integer(value: object) -> Optional[int]:
        """`value` as an `int` when it is an integral number that is not a `bool`: an `int`, or any type with
        `__index__` (`numpy.int64`, which is not an `int`); else None. A `bool` is not a number here (`True` would
        go out as `'True'` or `1`), nor is a `str`, a float or `numpy.bool_` (whose `__index__` raises)."""
        if isinstance(value, (bool, str)):
            return None
        try:
            return operator.index(value)  # type: ignore[arg-type]
        except TypeError:
            return None

    @staticmethod
    def _is_id_value(value: object) -> bool:
        """True for a value an id can be: a `str`, or an integral number that is not a `bool` (`_as_integer`:
        an `int`, `numpy.int64`, any type with `__index__`; `True` would go out as `'True'`). A float, bytes, a
        list or any other type is not an id: its `str()` (`'1.0'`, `"b'a'"`, `"['a']"`) names no object."""
        return isinstance(value, str) or APIBase._as_integer(value) is not None

    @staticmethod
    def _require_id_type(value: object, argument: str) -> None:
        """Raise `ValueError` naming `argument` when `value` is not a `str` or an integral number
        (`_is_id_value`)."""
        if not APIBase._is_id_value(value):
            raise ValueError(f'{argument} must be an id (a str or an int), not {type(value).__name__} {value!r}')

    @staticmethod
    def _require_name_type(value: object, argument: str) -> None:
        """Raise `ValueError` naming `argument` when `value` is not a `str`: a name is text."""
        if not isinstance(value, str):
            raise ValueError(f'{argument} must be a name (a str), not {type(value).__name__} {value!r}')

    @staticmethod
    def _require_nonblank_id(value: object, argument: str) -> str:
        """
        Return `value` as text with its surrounding whitespace stripped, or raise `ValueError` when it is blank,
        so a route never reads a blank id as absent and acts on more than the caller meant, or when it is not a
        `str` or an `int` (`_require_id_type`). Send the returned value, not the argument: `' a '` goes out as
        `'a'`, as `_require_id_sequence` does for a list. A name is not an id: check it with
        `_require_nonblank_name`, which keeps it as given.
        """
        if APIBase._is_blank(value):
            raise ValueError(f'{argument} must name an object; it is blank')
        APIBase._require_id_type(value, argument)
        return APIBase._as_text(value).strip()

    @staticmethod
    def _require_nonblank_name(value: object, argument: str) -> str:
        """Return `value` AS GIVEN, or raise `ValueError` when it is blank or not a `str`. For a name (a scenario,
        type curve, saved combo or qualifier name), which may hold spaces of its own: stripping it could select an
        object the caller did not name."""
        if APIBase._is_blank(value):
            raise ValueError(f'{argument} is blank; pass a name')
        APIBase._require_name_type(value, argument)
        return APIBase._as_text(value)

    @staticmethod
    def _optional_nonblank(value: object, argument: str) -> Optional[str]:
        """`None` for a value that is not given; otherwise `value` as text, stripped, or `ValueError` when it is
        blank (an unresolved lookup) or not an id (`_require_id_type`). A filter that is given but blank must not be
        dropped: the request would then filter on less than the caller named. For a name, use
        `_optional_nonblank_name`; for a date, `_optional_nonblank_date`."""
        if value is None:
            return None
        if APIBase._is_blank(value):
            raise ValueError(f'{argument} is blank; pass a value or leave it out')
        APIBase._require_id_type(value, argument)
        return APIBase._as_text(value).strip()

    @staticmethod
    def _optional_nonblank_name(value: object, argument: str) -> Optional[str]:
        """`_optional_nonblank` for a name: `None` when not given, `ValueError` when blank or not a `str`, else the
        text AS GIVEN."""
        if value is None:
            return None
        if APIBase._is_blank(value):
            raise ValueError(f'{argument} is blank; pass a value or leave it out')
        APIBase._require_name_type(value, argument)
        return APIBase._as_text(value)

    @staticmethod
    def _optional_nonblank_date(value: object, argument: str) -> Optional[str]:
        """`_optional_nonblank` for a date filter: `None` when not given, `ValueError` when blank or not a `str`, a
        `datetime.date` or a `datetime.datetime`; else its text, stripped. A date or datetime goes out as its
        `str()` (`2024-01-31`, `2024-01-31 00:00:00`)."""
        if value is None:
            return None
        if APIBase._is_blank(value):
            raise ValueError(f'{argument} is blank; pass a value or leave it out')
        if not isinstance(value, (str, datetime.date)):
            raise ValueError(
                f'{argument} must be a date (a str, datetime.date or datetime.datetime), '
                f'not {type(value).__name__} {value!r}'
            )
        return APIBase._as_text(value).strip()

    @staticmethod
    def _require_id_sequence(ids: Sequence[str], argument: str) -> list[str]:
        """
        Return `ids` as a list of text ids, or raise when it names no id: a bare `str` (it would be sent one
        character per id), an empty sequence, a blank id (an unresolved lookup), or an element that is not a `str`
        or an `int` (`_require_id_type`, naming `argument[i]`). Each id is taken as text (`_as_text`) with its
        surrounding whitespace stripped, so `' a '` is sent as `'a'` and `1` as `'1'`. The list is taken FIRST, so
        a one-shot iterable cannot pass the check and then arrive empty, which would widen a delete to the whole
        group.
        """
        if isinstance(ids, str):
            raise ValueError(f'{argument} must be a sequence of ids, not a str')
        values = list(ids)
        if not values or any(APIBase._is_blank(value) for value in values):
            raise ValueError(f'{argument} must be a non-empty sequence of non-empty ids')
        for index, value in enumerate(values):
            APIBase._require_id_type(value, f'{argument}[{index}]')
        return [APIBase._as_text(value).strip() for value in values]

    @staticmethod
    def _require_at_most(count: int, limit: int, argument: str, noun: str) -> None:
        """
        Refuse a `count` above `limit` before any request: the route takes at most `limit` per request,
        and the methods that call this send one request, not several (a split write can leave its earlier
        requests applied when a later one fails). One request is not all or nothing: its 207 answers each
        record on its own. `argument` and `noun` name the parameter and what is counted in
        the message (`data holds 501 records; ...`).
        """
        if count > limit:
            raise ValueError(f'{argument} holds {count} {noun}; the route takes at most {limit} per request')

    @staticmethod
    def _require_whole_number(value: object, argument: str, minimum: int, maximum: Optional[int] = None) -> int:
        """
        Return `value` as an `int` when it is an integral number (`_as_integer`: an `int`, `numpy.int64`, any type
        with `__index__`) from `minimum` to `maximum` (no upper bound when `maximum` is None), or raise `ValueError`
        naming `argument`. A `bool` is refused (`True` is an `int` and would go out as `1`), and so are a `float` and
        a numeric `str`: the query value must be the number the caller meant. Takes `object` because an untyped
        caller can pass anything; the check is the point. Send `str()` of the returned `int`, not of `value`.
        """
        bounds = f'from {minimum} to {maximum}' if maximum is not None else f'of {minimum} or more'
        number = APIBase._as_integer(value)
        if number is None or number < minimum or (maximum is not None and number > maximum):
            raise ValueError(f'{argument} must be a whole number {bounds}, not {value!r}')
        return number

    @staticmethod
    def _split_ids(ids: Union[str, Sequence[str]], argument: str) -> list[str]:
        """
        Return `ids` as a list of ids, or raise when it names no id or holds an empty one.

        A sequence is checked by `_require_id_sequence` (empty, an empty id, or a bare `str`
        refused; the whitespace around each id stripped). A `str` is taken as one id or a list the caller
        joined with `,`, and is split on `,`, with the whitespace around each element stripped
        (`'a, b'` gives `['a', 'b']`): it is refused when it is empty or when an element is empty after
        stripping (`'a,'`, `','`, `'a,,b'`, `' '`, `'a, ,b'`). Either would send a blank id (`wells=` or
        `wells=a,`).
        """
        if isinstance(ids, str):
            id_list = [element.strip() for element in ids.split(',')]
            if any(APIBase._is_blank(element) for element in id_list):
                raise ValueError(f'{argument} must name at least one id, with no empty id between commas')
            return id_list
        return APIBase._require_id_sequence(ids, argument)

    @staticmethod
    def _split_names(names: Union[str, Sequence[str]], argument: str) -> list[str]:
        """
        Return `names` as a list of names, or raise when it names none or holds a blank one.

        A sequence is kept AS GIVEN, each name as text (`_as_text`): a name may hold spaces of its own. A `str`
        is a list the caller joined with `,` (or one name): it is split on `,` and the whitespace around each
        element is stripped, as the joined form puts it there (`'P50, P90'` gives `['P50', 'P90']`). A name
        with surrounding spaces, or with a comma, goes in a sequence. A bare `str` that is empty, or an empty
        element (`'a,'`, `'a, ,b'`), and an empty or blank element of a sequence, raise `ValueError`.
        """
        if isinstance(names, str):
            name_list = [element.strip() for element in names.split(',')]
            if any(APIBase._is_blank(element) for element in name_list):
                raise ValueError(f'{argument} must name at least one name, with no blank name between commas')
            return name_list
        values = list(names)
        if not values or any(APIBase._is_blank(value) for value in values):
            raise ValueError(f'{argument} must be a non-empty sequence of non-blank names')
        for index, value in enumerate(values):
            APIBase._require_name_type(value, f'{argument}[{index}]')
        return [APIBase._as_text(value) for value in values]

    @staticmethod
    def _require_any_filter(
        filters: Mapping[str, tuple[str, object]], parameters: str, *, names: Collection[str] = ()
    ) -> dict[str, str]:
        """Return the given entries of `filters` as text, or raise if none is given.

        Shared by every delete the API refuses to run unfiltered -- company/project/
        project-company wells, scenarios, type curves, proposed wells, production comments.
        A value of `None` is not given and is left out. A blank value (`_is_blank`: empty or
        only whitespace, the shape of an unresolved lookup) raises `ValueError` naming the
        caller's keyword: through 3.3.1 it was dropped, so `chosen_id=''` with a real
        `data_source` sent `?dataSource=...` alone and deleted on a wider filter than the caller
        named.

        `filters` maps each API query key to `(keyword, value)`, the caller-facing keyword argument
        that holds it, because the two differ (`well_id` is the parameter, `id` is the query key).
        `parameters` names the keywords for the "none given" message. A value is sent stripped,
        except under a key in `names` (a scenario or type-curve `name`), which is sent as given.

        Distinct from `production._delete_filters`, which is NOT this shape: that
        endpoint requires one SPECIFIC filter (`well`) rather than any one of several,
        and additionally type-checks it. Don't unify them.
        """
        present: dict[str, str] = {}
        for key, (keyword, value) in filters.items():
            if key in names:
                text = APIBase._optional_nonblank_name(value, keyword)
            else:
                text = APIBase._optional_nonblank(value, keyword)
            if text is not None:
                present[key] = text
        if not present:
            raise ValueError(f'Must provide at least one of {parameters}')

        return present

    # Provenance: the comma-joined `columns` wire format of `econ_runs` was verified live against the API in its
    # unencoded form; the econ-model assignment DELETE answering a comma-joined `wells` with 400 was verified live
    # 2026-11-21; the 400 to a comma-joined forecast-outputs `well` was verified live 2026-11-05.
    @staticmethod
    def _build_params_string(filters: Optional[QueryFilters] = None) -> str:
        """Render `filters` as a query string, or `''` when there is nothing to send.

        `None` values are DROPPED rather than rendered, matching how `requests` treats a
        `None` in `params`. The previous f-string interpolation emitted the literal text
        `None` (`?take=None`), which the API rejects on any numeric field.

        Values are percent-encoded, so a filter carrying `&`, `=`, `#`, a space or a
        non-ASCII character (a project or well name, say) no longer corrupts the query.

        `,` is deliberately left LITERAL via `safe`, and `quote` is used instead of the
        `urlencode` default `quote_plus` so a space encodes as `%20` rather than `+`.
        `econ_runs` comma-joins its `columns` filter. The API accepts that comma-separated wire
        format in its unencoded form, so encoding the separator would break a working request,
        for no benefit: `,` is a legal unencoded query character
        (RFC 3986 sub-delim). Not every route takes a comma list: the econ-model assignment DELETE (`_econ_model_base`)
        answers a comma-joined `wells` of two or more ids with 400,
        so it sends one repeated `wells` key per id (the sequence rule below). Do
        NOT add `+` to `safe` to match -- a literal `+` is decoded as a space under
        form-urlencoded query rules, so `quote` correctly emits it as `%2B`.

        A non-`str` sequence value repeats its key once per element (`{'well': ['a', 'b']}` ->
        `?well=a&well=b`), which is how the forecast-outputs `well` filter and the v2 type-curve
        `phase` filter take several values; a comma-joined `well` is a 400. A `str` value is
        never split. An `int` value is rendered with `str`.
        """
        pairs = [(key, value) for key, value in (filters or {}).items() if value is not None]

        return '?' + urlencode(pairs, doseq=True, safe=',', quote_via=quote) if pairs else ''

    @staticmethod
    def _filter_value_batches(
        filters: Optional[QueryFilters], key: str, limit: int = WELL_FILTER_LIMIT
    ) -> list[Optional[QueryFilters]]:
        """Split a repeated-key filter list longer than `limit` into filters of at most `limit` values each.

        An empty list, a blank string, and a list with a blank element are refused with `ValueError` (each would
        send no `key`, or `key=`, and may widen the request to every row). Every key this is used with holds
        ids, so the values are sent as text (`_as_text`), stripped.
        `None`, a single value, and a list at or under the limit pass through as one batch. A longer list is
        de-duplicated first, so a repeated id does not return its rows twice, then cut with `more_itertools.chunked`
        (the same chunker the batched writes use). The batches cover disjoint values, so their rows concatenate and
        their counts add.

        A split into more than one batch refuses a `skip` or `cursor` filter with `ValueError`, before any
        request: each batch request would carry it, so `skip=10` would skip 10 rows per batch and a cursor
        from one batch means nothing to the next. A single batch keeps them. A `skip` of `0` or `'0'` skips
        nothing, so it is not refused; every batch carries it.
        """
        if filters is None:
            return [None]

        values = filters.get(key)
        if values is None or isinstance(values, int):
            return [filters]
        if isinstance(values, str):
            if APIBase._is_blank(values):
                raise ValueError(f'{key!r} is blank: pass at least one value, or leave {key!r} out to read all')
            return [{**filters, key: values.strip()}]
        value_list = list(values)
        if not value_list:
            # `_build_params_string` drops an empty list, so the request would carry no `key` and read or count
            # every row: a caller whose lookup found no ids would get the whole table.
            raise ValueError(f'{key!r} is an empty list: pass at least one value, or leave {key!r} out to read all')
        blank_positions = [index for index, value in enumerate(value_list) if APIBase._is_blank(value)]
        if blank_positions:
            # A blank element goes out as `key=`, which a route may read as no filter.
            raise ValueError(f'{key!r}[{blank_positions[0]}] is blank: pass ids only (an unresolved lookup?)')
        for index, value in enumerate(value_list):
            APIBase._require_id_type(value, f'{key!r}[{index}]')
        stripped = [APIBase._as_text(value).strip() for value in value_list]
        if len(stripped) <= limit:
            return [{**filters, key: stripped}]

        batches: list[Optional[QueryFilters]] = []
        for batch_values in chunked(dict.fromkeys(stripped), limit):
            batch: dict[str, Union[str, int, Sequence[str], None]] = {**filters, key: list(batch_values)}
            batches.append(batch)

        if len(batches) > 1:
            paging_keys = APIBase._paging_filters_in(filters)
            if paging_keys:
                raise ValueError(
                    f'{paging_keys[0]!r} cannot be combined with more than {limit} distinct {key!r} values: the '
                    f'{key!r} list is split into requests of {limit} values each, and every request would apply '
                    f'{paging_keys[0]!r} on its own. Page through fewer {key!r} values, or drop {paging_keys[0]!r}.'
                )

        return batches

    @staticmethod
    def _paging_filters_in(filters: Optional[QueryFilters]) -> list[str]:
        """The paging filters (`skip`, `cursor`) that `filters` sets, in that order. A `skip` of 0 (or '0') is a
        no-op and is not counted. A caller that splits one read into several requests refuses these, because each
        request would apply them on its own."""
        if filters is None:
            return []
        return [
            key
            for key in _PAGING_FILTER_KEYS
            if filters.get(key) is not None and not (key == 'skip' and str(filters.get(key)) == '0')
        ]

    def _get_items_in_value_batches(
        self,
        build_url: Callable[[Optional[QueryFilters]], str],
        filters: Optional[QueryFilters],
        key: str,
        params: Optional[QueryParams] = None,
    ) -> ItemList:
        """GET every row matching `filters`, splitting a `key` list longer than `WELL_FILTER_LIMIT` into
        requests of at most that many distinct values (`_filter_value_batches`, which also refuses `skip` and
        `cursor` on a split). `build_url` turns one batch's filters into the request url; `params` goes with
        every request. The rows of the batches are concatenated in request order, unsorted.
        """
        items: ItemList = []
        for batch_filters in self._filter_value_batches(filters, key):
            items.extend(self._get_items(build_url(batch_filters), params))

        return items

    def _count_items_in_value_batches(
        self, build_url: Callable[[Optional[QueryFilters]], str], filters: Optional[QueryFilters], key: str
    ) -> int:
        """Count the rows matching `filters` with one HEAD request per batch of `_filter_value_batches` (see
        `_get_items_in_value_batches`) and return the sum. The batches cover disjoint values, so the counts add.
        """
        return sum(
            self._count_items(build_url(batch_filters)) for batch_filters in self._filter_value_batches(filters, key)
        )

    @staticmethod
    def _keysort(items: ItemList, order: Mapping[str, int], reverse: bool = False) -> ItemList:
        """
        Return an iterable of dictionaries where each dictionary has
        its keys sorted by the given `order`. The `order` is a mapping
        that defines the key => integer index to order by.

        `order` positions must be non-negative, distinct, non-`bool` integers; gaps are
        allowed and sort as empty strings. Validated once here rather than per item,
        because a negative position would index from the end of the key and silently
        drop another key's value, and a duplicate would silently discard one of the
        two. `bool` and other `int` subclasses are rejected rather than coerced, so a
        stray `True` cannot tie with position 1.
        """
        # `bool` is an `int` subclass and `True == 1`, so a bool position would slip through
        # the distinctness check by comparing equal to a real position. Excluded by name
        # rather than via `type(...) is int`, which would also reject `IntEnum` and
        # `numpy.int64` -- both genuine ints that satisfy the `Mapping[str, int]` annotation.
        non_integer = sorted(
            key for key, position in order.items() if not isinstance(position, int) or isinstance(position, bool)
        )
        if non_integer:
            raise ValueError(f'`order` positions must be non-bool ints; got other types for {non_integer}')

        negative = sorted(key for key, position in order.items() if position < 0)
        if negative:
            raise ValueError(f'`order` positions must be non-negative; got negative for {negative}')

        duplicated = sorted(position for position, count in Counter(order.values()).items() if count > 1)
        if duplicated:
            raise ValueError(f'`order` positions must be distinct; positions {duplicated} are reused')

        # A constant of `order`, so computed once rather than per item.
        key_width = max(order.values(), default=-1) + 1

        def sort_by_key(item: Item) -> list[str]:
            """
            Build one item's comparison key: each ordering value placed at the
            position `order` assigns it, stringified so the keys are comparable.

            Assembled by WRITING to `order[key]`. Reading `values[order[key]]`
            instead applies the inverse permutation, and the two agree only when
            `order` composed with the item's own key sequence is self-inverse --
            a property of the payload, not of `order` alone. ComboCurve does NOT
            serialize keys uniformly -- projects/scenarios/forecasts lead with
            `createdAt` (self-inverse), while econ models, type curves and wells
            lead with `id` and econ runs arrive `id, runDate, status`. Those were
            therefore sorted by `updatedAt` / `status` instead of the declared key.
            """
            sortable_by_position: list[str] = [''] * key_width

            for key, position in order.items():
                if key not in item:
                    # Absent ordering key: record it on the item, which callers have always
                    # seen padded in. (`item.setdefault(key, None)` would work equally well
                    # here; what must NOT happen is binding its RETURN value -- typeshed
                    # collapses that to `None` for a value type that already admits None,
                    # which makes the branches below unreachable under warn_unreachable.)
                    item[key] = None

                value = item[key]
                if value is None:
                    sortable_by_position[position] = ''

                elif not isinstance(value, str):
                    sortable_by_position[position] = str(value)

                else:
                    sortable_by_position[position] = value

            return sortable_by_position

        return list(sorted(items, key=sort_by_key, reverse=reverse))

    @staticmethod
    def extract_id(
        items: Union[Item, ItemList], name: str, name_key: str = 'name', id_key: str = 'id'
    ) -> Optional[str]:
        id_: Optional[str] = None

        if not isinstance(items, (dict, list)):
            # Statically unreachable given the annotation, kept as a runtime guard
            # for untyped callers.
            warnings.warn(  # type: ignore[unreachable]
                f'Expected items to be a dict or list, got {type(items)}', RuntimeWarning, stacklevel=2
            )
            return

        elif isinstance(items, dict):
            id_ = str(items.get(id_key))

        elif isinstance(items, list):
            # iterate over the list of dict until name is found, and extract id
            for item in items:
                if item.get(name_key) == name:
                    id_ = str(item.get(id_key))
                    break

        if id_ is None:
            warnings.warn(f'Could not find `id` for {name}', UserWarning, stacklevel=2)
        return id_

    @staticmethod
    def index_of(items: ItemList, value: str, key: str = 'id') -> Union[int, None]:
        if not isinstance(items, list):
            # Statically unreachable given the annotation, kept as a runtime guard
            # for untyped callers.
            warnings.warn(  # type: ignore[unreachable]
                f'Expected items to be a list, got {type(items)}', RuntimeWarning, stacklevel=2
            )
            return

        # iterate over the list of dict until value is found, return index
        key_exists = False
        for i, item in enumerate(items):
            if key in item:
                key_exists = True

                if item[key] == value:
                    return i

        if not key_exists:
            warnings.warn(f'Key `{key}` does not exist in items', UserWarning, stacklevel=2)
        else:
            warnings.warn(f'Could not find {value} for {key}', UserWarning, stacklevel=2)

        return None
