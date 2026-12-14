"""Structured, parallel batch-write support.

This intentionally departs from the package's usual `ItemList` return. Batch
writes to ComboCurve reply with **207 Multi-Status**
(`{successCount, failedCount, results[], generalErrors}`) where `results[i]`
corresponds positionally to the request payload's item `i`. Flattening that to
an `ItemList` (as `_post_items` / `_put_items` do) discards which records were
rejected, so a no-exception write looks like a full success even when records
failed. `BatchWriteResult` preserves the envelope so callers can detect and
report partial failures.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .base import Item, ItemList


@dataclass(frozen=True)
class ChunkSpec:
    """One chunk of a batched write, before it is sent."""

    index: int  # 0-based chunk number (order the chunks were split from the payload)
    offset: int  # index of this chunk's first record in the full payload
    records: ItemList  # the chunk's records, sent as the request body


@dataclass
class BatchChunk:
    """One chunk of a batched write and its parsed 207 result."""

    index: int  # 0-based chunk number (order the chunks were split from the payload)
    offset: int  # index of this chunk's first record in the full payload
    count: int  # number of records in this chunk
    http_status: int  # 0 when no response was received (the connection failed)
    success_count: int = 0
    failed_count: int = 0
    results: ItemList = field(default_factory=list)  # 207 results[], aligned to this chunk's payload
    general_errors: ItemList = field(default_factory=list)
    error_message: str = ''  # set on whole-chunk failure (4xx/5xx, exhausted 429 retries, lost connection)
    # True when the server may have applied some of the chunk's records that are not reported as applied: a
    # whole-chunk failure of a write that got a 5xx status, a 2xx with no 207 envelope or with a `results`
    # list of the wrong length, or an error after it was sent (a lost connection, an unexpected exception);
    # and a chunk that was answered record by record when any record result carries `mayHaveApplied: True`
    # (an unreadable result). Do not send such records again without first checking what the server holds;
    # a second send can write them twice.
    may_have_applied: bool = False

    @property
    def is_chunk_failure(self) -> bool:
        """True when the whole chunk failed (vs. individual records in `results`): it has an error message,
        no response was received (`http_status` 0), or the status is 400 or above. The status counts on
        its own because an error response can have an empty body. A chunk answered record by record is not
        a chunk failure, even when some record results carry `mayHaveApplied: True` (`may_have_applied`
        says so)."""
        return bool(self.error_message) or self.http_status == 0 or self.http_status >= 400


@dataclass
class BatchWriteResult:
    """Aggregated result of a batched write across all chunks.

    `results` is stitched back into the original payload order, so
    `results[i]` corresponds to the input `data[i]`. A record the server did not answer readably holds a
    placeholder: `status` `ChunkFailed` (its chunk failed as a whole) or `Error` (its own result was not a JSON
    object), with `mayHaveApplied` and an `errors` list. A placeholder's `code` is the chunk's HTTP status when
    that was an error (4xx/5xx), and 0 otherwise: 0 when no response was received, and 0 when the server
    answered 2xx (a body that is not a 207 envelope, a `results` list of the wrong length, an unreadable
    result), so that no placeholder carries a 2xx `code`, which reads as a success.
    """

    success_count: int
    failed_count: int
    results: ItemList  # per-record, in the original payload order
    general_errors: ItemList
    chunks: list[BatchChunk]

    @property
    def ok(self) -> bool:
        """True iff every record succeeded and no chunk failed wholesale."""
        return self.failed_count == 0 and not any(c.is_chunk_failure for c in self.chunks)


class BatchProgressCallbackError(Exception):
    """The `on_progress` callback of a batched write raised. The write itself finished: every chunk was
    sent, and `result` holds what each chunk got back. The callback's own exception is `__cause__`.

    Raised after the last chunk, not at the callback's failure: the pool sends every chunk anyway (its
    `with` block waits for them), so an earlier raise would only lose the results of records the server
    already holds."""

    def __init__(self, result: BatchWriteResult) -> None:
        super().__init__('the on_progress callback raised; the batched write finished and `result` holds it')
        self.result = result


@dataclass
class _RateLimitState:
    """Shared 429 coordination across batch-write worker threads: a 429 in any
    worker pauses every worker until the quota window resets."""

    pause_seconds: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    resume_at: float = 0.0

    def wait_if_limited(self) -> None:
        """Block until any active rate-limit pause has elapsed."""
        with self.lock:
            deadline = self.resume_at
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)

    def set_limited(self, retry_after_seconds: float | None = None) -> None:
        """Record a 429 hit — all workers pause for `retry_after_seconds` (the response's
        `Retry-After`) when given, else for `pause_seconds`."""
        pause = self.pause_seconds if retry_after_seconds is None else retry_after_seconds
        with self.lock:
            self.resume_at = max(self.resume_at, time.monotonic() + pause)


def _whole_chunk_failure(
    chunk_spec: ChunkSpec, *, http_status: int, error_message: str, may_have_applied: bool
) -> BatchChunk:
    """A chunk that failed as a whole, with one placeholder result per record.

    The placeholders keep `BatchWriteResult.results[i]` aligned with `data[i]` after the chunks are
    stitched together; without them every later chunk's results shift left, and a caller that picks
    records to resend by position picks the wrong ones. Each has the shape of a 207 error element. Its `code`
    is `http_status`, except that a 2xx status (a chunk the server took, from `chunk_from_207_body`) gives
    `code` 0: a placeholder is a failure, and a 2xx `code` reads as a success to a caller that checks `code`.
    """
    count = len(chunk_spec.records)
    record_code = 0 if 200 <= http_status < 300 else http_status

    def placeholder() -> Item:
        # Built fresh per record: a shallow copy of one dict would share the nested `errors` list, so a
        # caller that edits one record's errors would edit them all.
        return {
            'status': 'ChunkFailed',
            'code': record_code,
            'errors': [{'name': 'ChunkFailed', 'message': error_message}],
            'mayHaveApplied': may_have_applied,
        }

    return BatchChunk(
        index=chunk_spec.index,
        offset=chunk_spec.offset,
        count=count,
        http_status=http_status,
        failed_count=count,
        results=[placeholder() for _ in range(count)],
        error_message=error_message,
        may_have_applied=may_have_applied,
    )


# A per-record result with one of these statuses failed, whatever its `code` (`_record_failed`).
_FAILED_RECORD_STATUSES = frozenset({'Error', 'ChunkFailed'})


def _record_failed(result: Item) -> bool:
    """True when one 207 `results` element reports a failed record: its `status` is `Error` (or a placeholder's
    `ChunkFailed`), it has a non-empty `errors` list, or its `code` is an int outside 200-299. A result with none
    of these (`{'status': 'Created', 'code': 201}`, a bare `{'status': 'Updated'}`) succeeded."""
    if result.get('status') in _FAILED_RECORD_STATUSES or result.get('errors'):
        return True
    code = result.get('code')
    return isinstance(code, int) and not isinstance(code, bool) and not 200 <= code < 300


def _unreadable_result() -> Item:
    """The placeholder for a `results` element that is not a JSON object: it keeps the record's position, and
    marks the record failed with `mayHaveApplied` True, because the chunk was taken (a 2xx) and nothing says
    what the server did with this record. Its `code` is 0, not the chunk's 2xx status, which reads as a
    success."""
    return {
        'status': 'Error',
        'code': 0,
        'errors': [
            {
                'name': 'UnreadableResult',
                'message': (
                    "the server's result for this record was unreadable (not a JSON object): "
                    'the server may have applied this record'
                ),
            }
        ],
        'mayHaveApplied': True,
    }


def chunk_from_207_body(chunk_spec: ChunkSpec, http_status: int, body: object) -> BatchChunk:
    """The `BatchChunk` of a chunk whose request succeeded, from its decoded 207 body.

    `body` is the decoded JSON, or None when the body was not JSON. A body that is not a 207 envelope
    (not a JSON object, or an object whose `results` is not a list) is a whole-chunk failure with
    `may_have_applied=True`: the 2xx says the server took the request, and nothing says which records it
    wrote. Reading it as an empty envelope made `BatchWriteResult.ok` True and shifted every later
    chunk's `results` against `data`.

    A `results` list whose length differs from the chunk's record count is the same failure: `results[i]` is
    read as the answer for record `i`, and a short or long list breaks that pairing (3 results for 25 records
    says nothing about the other 22).

    A `results` element that is not a JSON object keeps its position: it is replaced by a placeholder that marks
    that record failed with `mayHaveApplied` True (`_unreadable_result`). Dropping it shifted every later result,
    and after stitching every later chunk's results, one place against `data`. `generalErrors` keeps only its
    object elements.

    `failed_count` is the larger of the failures counted from the per-record results (`_record_failed`) and the
    envelope's `failedCount` when that is an int (not a `bool`); `success_count` is the records left, at least 0.
    The results say which record failed, and a placeholder for an unreadable result is a failure the envelope
    cannot count; an envelope that counts more failures than its results show is not read as a cleaner write.
    The envelope's `successCount` is not read.

    `may_have_applied` is True when any record result carries `mayHaveApplied: True` (an unreadable-result
    placeholder, or a result the server marked so), so a caller that checks the chunk sees it. `is_chunk_failure`
    stays False for such a chunk: it says the chunk failed as a whole, and its records were answered one by one.
    """
    if not isinstance(body, dict) or not isinstance(body.get('results'), list):
        return _whole_chunk_failure(
            chunk_spec,
            http_status=http_status,
            error_message=(
                f'status {http_status} with a body that is not a 207 envelope (no `results` list): '
                'the server may have applied this chunk'
            ),
            may_have_applied=True,
        )
    envelope: dict[str, Any] = body
    results_raw = envelope['results']
    if len(results_raw) != len(chunk_spec.records):
        return _whole_chunk_failure(
            chunk_spec,
            http_status=http_status,
            error_message=(
                f'status {http_status} with {len(results_raw)} results for {len(chunk_spec.records)} records: '
                'the results cannot be matched to the records, and the server may have applied this chunk'
            ),
            may_have_applied=True,
        )
    general_raw = envelope.get('generalErrors') or []
    results: ItemList = [result if isinstance(result, dict) else _unreadable_result() for result in results_raw]
    failed_count = sum(1 for result in results if _record_failed(result))
    envelope_failed_count = envelope.get('failedCount')
    if isinstance(envelope_failed_count, int) and not isinstance(envelope_failed_count, bool):
        failed_count = max(failed_count, envelope_failed_count)
    return BatchChunk(
        index=chunk_spec.index,
        offset=chunk_spec.offset,
        count=len(chunk_spec.records),
        http_status=http_status,
        success_count=max(0, len(results) - failed_count),
        failed_count=failed_count,
        results=results,
        general_errors=[error for error in general_raw if isinstance(error, dict)],
        may_have_applied=any(result.get('mayHaveApplied') is True for result in results),
    )
