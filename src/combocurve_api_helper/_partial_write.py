"""The error of a split write whose later request failed after earlier requests were applied.

`APIBase._request_items_pages_chunks` sends a `data` longer than its `chunksize` as several requests in
order. When request k fails after requests 1 to k-1 were answered, those records are on the server; the
error raised carries their responses, so a caller can resume at `data[records_applied:]` instead of
sending the whole list again (which creates the first records twice on a create route).

The error is an instance of the exception that was actually raised AND of `PartialWriteError`: a
`requests.HTTPError` stays an `HTTPError`, a `requests.ReadTimeout` stays a `ReadTimeout`, so every
existing `except` clause still catches it. That takes one subclass per wrapped type, made on first use and
cached (`partial_write_error_type`); `__reduce__` rebuilds it by the wrapped type, so it pickles.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from requests import Response

    from .base import ItemList


class PartialWriteError(Exception):
    """Mixed into the exception a split write raised when a later request failed.

    Attributes:
        responses: the responses of the requests that succeeded, in order (a request whose response has a
            `Link` next page has one response per page).
        envelopes: their parsed JSON, flattened as `_post_items` returns it (one 207 envelope per request).
        records_applied: the number of records in the requests that succeeded: `data[:records_applied]`
            was answered with a success status, so read each envelope's per-record `results` for which
            records the server took. A request's records count once its first page answered: when a request
            whose response has a `Link` next page fails on a later page, its records are already counted.
        records_total: `len(data)`.
        failed_request_may_have_applied: True when the failed request may still have been applied (a 5xx,
            a connection lost after the request was sent, or an unexpected error), so
            `data[records_applied:records_applied + chunksize]` must be checked on the server before it is
            sent again. False for a 4xx or a request that was never sent.

    The exception that was raised is also `__cause__`.
    """

    # The type this error's class wraps; set on each class `partial_write_error_type` makes.
    _wrapped_type: type[BaseException] = Exception
    responses: list[Response]
    envelopes: ItemList
    records_applied: int
    records_total: int
    failed_request_may_have_applied: bool

    def __str__(self) -> str:
        detail = super().__str__()
        records_applied = getattr(self, 'records_applied', 0)
        records_total = getattr(self, 'records_total', 0)
        return (
            f'{detail} [split write: earlier requests applied {records_applied} of {records_total} records; '
            'their envelopes are on this error]'
        )

    def __reduce__(self) -> tuple[Any, ...]:
        return (_rebuild_partial_write_error, (self._wrapped_type, self.args, dict(self.__dict__)))


_types_by_wrapped: dict[type[BaseException], type[PartialWriteError]] = {}
_types_lock = threading.Lock()


def partial_write_error_type(wrapped_type: type[BaseException]) -> type[PartialWriteError]:
    """The subclass of both `PartialWriteError` and `wrapped_type`; one class per wrapped type."""
    with _types_lock:
        partial_type = _types_by_wrapped.get(wrapped_type)
        if partial_type is None:
            name = f'PartialWrite{wrapped_type.__name__}'
            partial_type = cast(
                'type[PartialWriteError]',
                type(
                    name,
                    (PartialWriteError, wrapped_type),
                    {'_wrapped_type': wrapped_type, '__module__': __name__, '__qualname__': name},
                ),
            )
            _types_by_wrapped[wrapped_type] = partial_type
        return partial_type


def _rebuild_partial_write_error(
    wrapped_type: type[BaseException], args: tuple[Any, ...], state: dict[str, Any]
) -> PartialWriteError:
    """The unpickle step of `PartialWriteError.__reduce__`."""
    partial_type = partial_write_error_type(wrapped_type)
    error = partial_type.__new__(partial_type, *args)
    error.args = args
    error.__dict__.update(state)
    return error


def partial_write_error(
    error: Exception,
    *,
    responses: list[Response],
    envelopes: ItemList,
    records_applied: int,
    records_total: int,
    failed_request_may_have_applied: bool,
) -> PartialWriteError:
    """`error` as a `PartialWriteError` of its own type: the same `args` and attributes (`response`,
    `request` of a `requests` exception), plus the partial-write fields. The caller raises it `from error`.
    `__init__` is not called: the wrapped type's signature is not known, and `args` and `__dict__` are its
    whole state."""
    partial_type = partial_write_error_type(type(error))
    wrapped = partial_type.__new__(partial_type, *error.args)
    wrapped.args = error.args
    wrapped.__dict__.update(error.__dict__)
    wrapped.responses = responses
    wrapped.envelopes = envelopes
    wrapped.records_applied = records_applied
    wrapped.records_total = records_total
    wrapped.failed_request_may_have_applied = failed_request_may_have_applied
    return wrapped
