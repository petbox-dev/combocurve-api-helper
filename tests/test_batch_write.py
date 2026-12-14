"""Unit tests for the batched-write driver (_request_batched) — no live API.

Answers `_transport._http_request` from the shared recording transport so we exercise chunking, parallel
completion, 207-envelope parsing, in-order stitching, and partial/whole-chunk
failure accounting deterministically.
"""

import threading
import time
from typing import Any

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper import (
    BatchChunk,
    BatchProgressCallbackError,
    BatchWriteResult,
    ComboCurveAPI,
    ComboCurveAuthError,
)
from combocurve_api_helper._batch import ChunkSpec
from combocurve_api_helper.base import APIBase
from tests.http_fakes import (
    FakeResponse,
    RecordedCall,
    install_recording_transport,
    install_responding_transport,
    make_offline_api,
)


def test_request_batched_chunks_and_stitches_207_in_order(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()

    def respond(call: RecordedCall) -> FakeResponse:
        n = len(call.body)
        return FakeResponse(
            207,
            {
                'successCount': n,
                'failedCount': 0,
                'results': [{'status': 'Success', 'well': rec['well']} for rec in call.body],
                'generalErrors': [],
            },
        )

    install_responding_transport(monkeypatch, respond)

    data: list[dict[str, Any]] = [{'well': f'w{i}', 'phase': 'oil', 'segments': []} for i in range(60)]
    result = api._request_batched('put', 'https://x/parameters', data, chunksize=25, max_workers=4)

    assert isinstance(result, BatchWriteResult)
    assert result.success_count == 60
    assert result.failed_count == 0
    assert result.ok
    # 3 chunks of 25/25/10; results stitched back into input order despite
    # parallel (out-of-order) completion.
    assert [c.count for c in result.chunks] == [25, 25, 10]
    assert [rec['well'] for rec in result.results] == [f'w{i}' for i in range(60)]


def test_request_batched_preserves_partial_and_whole_chunk_failures(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()

    def respond(call: RecordedCall) -> FakeResponse:
        if call.body[0]['well'] == 'BAD':
            return FakeResponse(400, {'generalErrors': [{'message': 'bad batch'}]})
        n = len(call.body)
        results = [{'status': 'Error' if i == 0 else 'Success'} for i in range(n)]
        return FakeResponse(207, {'successCount': n - 1, 'failedCount': 1, 'results': results, 'generalErrors': []})

    install_responding_transport(monkeypatch, respond)

    # chunk 0: 25 records, 1 fails in the 207; chunk 1: 25 records, whole-chunk 400.
    data: list[dict[str, Any]] = (
        [{'well': f'w{i}'} for i in range(25)] + [{'well': 'BAD'}] + [{'well': f'x{i}'} for i in range(24)]
    )
    result = api._request_batched('put', 'https://x/parameters', data, chunksize=25, max_workers=4)

    assert not result.ok
    assert result.success_count == 24
    assert result.failed_count == 1 + 25  # 1 per-record in chunk 0, all 25 in the failed chunk 1
    assert any(c.is_chunk_failure for c in result.chunks)


def test_a_result_that_is_not_an_object_keeps_the_later_chunks_aligned_with_data(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()

    def respond(call: RecordedCall) -> FakeResponse:
        results: list[Any] = [{'status': 'Created', 'code': 201, 'well': rec['well']} for rec in call.body]
        if call.body[0]['well'] == 'w0':
            results[3] = 'not an object'  # the first chunk's fourth result is unreadable
        n = len(call.body)
        return FakeResponse(207, {'successCount': n, 'failedCount': 0, 'results': results, 'generalErrors': []})

    install_responding_transport(monkeypatch, respond)
    data: list[dict[str, Any]] = [{'well': f'w{i}'} for i in range(12)]

    result = api._request_batched('post', 'https://x/wells', data, chunksize=5, max_workers=1)

    assert len(result.results) == len(data)
    for position, record in enumerate(data):
        if position == 3:
            assert result.results[position]['mayHaveApplied'] is True
        else:
            assert result.results[position]['well'] == record['well']
    assert (result.success_count, result.failed_count) == (11, 1)
    assert not result.ok


def test_request_batched_does_not_send_a_write_again_after_a_gateway_5xx(monkeypatch: MonkeyPatch) -> None:
    """The server behind the gateway may have applied the chunk: a second send could write it twice."""
    api = make_offline_api()
    monkeypatch.setattr(time, 'sleep', lambda _s: None)  # skip real backoff
    # One queued response: a second send would raise IndexError inside the chunk.
    transport = install_recording_transport(monkeypatch, FakeResponse(503, {'error': 'temporarily unavailable'}))
    data: list[dict[str, Any]] = [{'well': f'w{i}'} for i in range(10)]
    result = api._request_batched('put', 'https://x', data, chunksize=25, max_workers=1)

    assert not result.ok
    assert result.failed_count == 10
    assert len(transport.calls) == 1  # one 503, not sent again
    (chunk,) = result.chunks
    assert chunk.http_status == 503
    assert chunk.error_message is not None
    assert chunk.error_message.startswith('gateway status 503: the server may have applied this chunk')
    assert chunk.may_have_applied


def test_request_batched_does_not_retry_non_gateway_5xx(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()
    monkeypatch.setattr(time, 'sleep', lambda _s: None)
    transport = install_recording_transport(monkeypatch, FakeResponse(500, {'error': 'boom'}))
    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    assert not result.ok
    assert result.failed_count == 1
    assert len(transport.calls) == 1  # 500 is not a retryable gateway status


def test_request_batched_reports_a_gateway_error_page_that_is_not_json(monkeypatch: MonkeyPatch) -> None:
    """A real gateway 503 carries an HTML page, so `json()` raises and the text is the detail."""
    api = make_offline_api()
    page = '<html><body>503 Service Unavailable</body></html>'
    install_recording_transport(monkeypatch, FakeResponse(503, text=page))
    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    (chunk,) = result.chunks
    assert chunk.failed_count == 1
    assert chunk.error_message == f'gateway status 503: the server may have applied this chunk; {page}'


def test_request_batched_reads_a_success_with_no_json_body_as_a_failure_that_may_have_applied(
    monkeypatch: MonkeyPatch,
) -> None:
    api = make_offline_api()
    install_recording_transport(monkeypatch, FakeResponse(207, text=''))
    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    assert not result.ok
    (chunk,) = result.chunks
    assert chunk.http_status == 207
    assert chunk.is_chunk_failure and chunk.may_have_applied
    assert (chunk.success_count, chunk.failed_count, len(result.results)) == (0, 1, 1)


def test_request_batched_reports_a_500_on_a_write_as_possibly_applied(monkeypatch: MonkeyPatch) -> None:
    # Nothing shows that a ComboCurve 500 is atomic: "safe to resend" would be a guess.
    api = make_offline_api()
    install_recording_transport(monkeypatch, FakeResponse(500, {'error': 'boom'}))
    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    (chunk,) = result.chunks
    assert chunk.may_have_applied
    assert chunk.error_message.startswith('server status 500: the server may have applied this chunk')


def test_request_batched_reports_a_4xx_on_a_write_as_not_applied(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()
    install_recording_transport(monkeypatch, FakeResponse(400, {'error': 'bad'}))
    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    (chunk,) = result.chunks
    assert not chunk.may_have_applied


def test_request_batched_reports_an_error_status_with_an_empty_body_as_a_chunk_failure(
    monkeypatch: MonkeyPatch,
) -> None:
    api = make_offline_api()
    install_recording_transport(monkeypatch, FakeResponse(400, text=''))
    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    assert not result.ok
    (chunk,) = result.chunks
    assert chunk.is_chunk_failure
    assert chunk.error_message == 'HTTP 400'


class _AuthThatFailsOnFetch:
    """Answers the first `good_fetches` header fetches, then raises `ComboCurveAuthError`."""

    def __init__(self, good_fetches: int) -> None:
        self.good_fetches = good_fetches
        self.lock = threading.Lock()

    def get_auth_headers(self) -> dict[str, str]:
        with self.lock:
            if self.good_fetches <= 0:
                raise ComboCurveAuthError('token refused')
            self.good_fetches -= 1
        return {}


def _echo_207(call: RecordedCall) -> FakeResponse:
    count = len(call.body)
    return FakeResponse(207, {'successCount': count, 'failedCount': 0, 'results': [{'status': 'OK'}] * count})


def test_request_batched_keeps_every_chunk_when_a_later_token_fetch_raises(monkeypatch: MonkeyPatch) -> None:
    # 50 records in chunks of 10, the second token fetch raising: the first chunk was sent and its result
    # must reach the caller; the chunks whose token fetch raised were not sent.
    api = ComboCurveAPI(auth=_AuthThatFailsOnFetch(good_fetches=1))
    transport = install_responding_transport(monkeypatch, _echo_207)
    data: list[dict[str, Any]] = [{'well': f'w{i}'} for i in range(50)]

    result = api._request_batched('put', 'https://x', data, chunksize=10, max_workers=1)

    assert len(transport.calls) == 1
    assert [chunk.is_chunk_failure for chunk in result.chunks] == [False, True, True, True, True]
    assert [chunk.may_have_applied for chunk in result.chunks] == [False] * 5
    assert 'ComboCurveAuthError' in result.chunks[1].error_message
    assert (result.success_count, result.failed_count, len(result.results)) == (10, 40, 50)


def test_request_batched_reports_an_unexpected_error_after_the_send_as_possibly_applied(
    monkeypatch: MonkeyPatch,
) -> None:
    api = make_offline_api()
    install_recording_transport(monkeypatch, RuntimeError('socket layer bug'))

    result = api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=25, max_workers=1)

    (chunk,) = result.chunks
    assert chunk.is_chunk_failure and chunk.may_have_applied
    assert chunk.http_status == 0
    # Caught in the chunk's own send (`_transport._send_batch_chunk`), not by the per-future fallback.
    assert chunk.error_message.startswith('unexpected error (RuntimeError): the server may have applied this chunk')


def test_request_batched_reports_a_worker_that_raised_as_possibly_applied(monkeypatch: MonkeyPatch) -> None:
    # A second line of defence: `_send_one_chunk` itself raising does not discard the other chunks.
    api = make_offline_api()
    install_responding_transport(monkeypatch, _echo_207)
    original = APIBase._send_one_chunk

    def send_one_chunk(self: APIBase, method: str, url: str, chunk_spec: ChunkSpec, rate_limit: Any) -> BatchChunk:
        if chunk_spec.index == 1:
            raise ValueError('worker bug')
        return original(self, method, url, chunk_spec, rate_limit)

    monkeypatch.setattr(APIBase, '_send_one_chunk', send_one_chunk)
    data: list[dict[str, Any]] = [{'well': f'w{i}'} for i in range(20)]

    result = api._request_batched('put', 'https://x', data, chunksize=10, max_workers=2)

    assert [chunk.is_chunk_failure for chunk in result.chunks] == [False, True]
    assert result.chunks[1].may_have_applied
    assert 'ValueError' in result.chunks[1].error_message
    assert len(result.results) == 20


def test_request_batched_does_not_swallow_a_keyboard_interrupt(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()

    def send_one_chunk(self: APIBase, method: str, url: str, chunk_spec: ChunkSpec, rate_limit: Any) -> BatchChunk:
        raise KeyboardInterrupt

    monkeypatch.setattr(APIBase, '_send_one_chunk', send_one_chunk)

    with pytest.raises(KeyboardInterrupt):
        api._request_batched('put', 'https://x', [{'well': 'w0'}], chunksize=10, max_workers=1)


def test_request_batched_keeps_the_result_when_on_progress_raises(monkeypatch: MonkeyPatch) -> None:
    api = make_offline_api()
    transport = install_responding_transport(monkeypatch, _echo_207)
    seen: list[int] = []

    def on_progress(chunk: BatchChunk) -> None:
        seen.append(chunk.index)
        if len(seen) == 1:
            raise ValueError('callback bug')

    data: list[dict[str, Any]] = [{'well': f'w{i}'} for i in range(30)]

    with pytest.raises(BatchProgressCallbackError) as caught:
        api._request_batched('put', 'https://x', data, chunksize=10, max_workers=1, on_progress=on_progress)

    assert len(transport.calls) == 3
    assert caught.value.result.success_count == 30
    assert caught.value.result.ok
    assert isinstance(caught.value.__cause__, ValueError)
    assert sorted(seen) == [0, 1, 2]  # the callback still sees every chunk
