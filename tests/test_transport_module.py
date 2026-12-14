"""The transport split out of `base.py`: the names `base` still re-exports, the batch chunk spec, and the
pure 207-body parser -- no live API."""

from typing import Any, cast

import pytest

from combocurve_api_helper import _transport, base
from combocurve_api_helper._batch import BatchChunk, ChunkSpec, _whole_chunk_failure, chunk_from_207_body

RE_EXPORTED_NAMES = [
    '_CALL_DEADLINE_SECONDS',
    '_CONNECTION_BACKOFF_SECONDS',
    '_GATEWAY_BACKOFF_SECONDS',
    '_MAX_CONNECTION_RETRIES',
    '_MAX_REQUEST_RETRIES',
    '_MAX_RETRY_AFTER_SECONDS',
    '_RATE_LIMIT_DEFAULT_PAUSE_SECONDS',
    '_READ_ONLY_METHODS',
    '_REQUEST_TIMEOUT_SECONDS',
    '_RETRYABLE_GATEWAY_STATUSES',
    '_CallDeadlinePassed',
    '_gateway_retry_allowed',
    '_is_read_only',
    '_next_page_url_on_request_origin',
    '_request_was_never_sent',
    '_retry_after_seconds',
    '_retry_delay_seconds',
    '_retry_fits_before_deadline',
    '_safe_to_send_again',
    '_send_request',
    '_timeout_within',
    'get_next_page_url',
]


@pytest.mark.parametrize('name', RE_EXPORTED_NAMES)
def test_base_re_exports_the_transport_name(name: str) -> None:
    assert getattr(base, name) is getattr(_transport, name)


SPEC = ChunkSpec(index=2, offset=10, records=[{'id': 'a'}, {'id': 'b'}, {'id': 'c'}])


def test_207_body_is_parsed() -> None:
    body = {
        'successCount': 2,
        'failedCount': 1,
        'results': [{'status': 'Created'}, 'not an object', {'status': 'Error'}],
        'generalErrors': [{'name': 'E', 'message': 'm'}, 7],
    }

    chunk = chunk_from_207_body(SPEC, 207, body)

    assert (chunk.index, chunk.offset, chunk.count, chunk.http_status) == (2, 10, 3, 207)
    # The element that is not an object keeps its position as a failed placeholder, so `results[i]` stays the
    # answer for record `i`; the counts come from the per-record results (1 success, 2 failures).
    assert (chunk.success_count, chunk.failed_count) == (1, 2)
    assert len(chunk.results) == 3
    assert chunk.results[0] == {'status': 'Created'}
    assert chunk.results[2] == {'status': 'Error'}
    placeholder = chunk.results[1]
    assert placeholder['status'] == 'Error'
    assert placeholder['mayHaveApplied'] is True
    errors = placeholder['errors']
    assert isinstance(errors, list) and isinstance(errors[0], dict)
    assert errors[0]['name'] == 'UnreadableResult'
    assert "server's result for this record was unreadable" in str(errors[0]['message'])
    assert chunk.general_errors == [{'name': 'E', 'message': 'm'}]
    assert not chunk.is_chunk_failure


def test_the_counts_come_from_the_results_not_from_the_envelopes_claims() -> None:
    # The envelope says every record succeeded; the results say the second failed. The results win.
    body = {
        'successCount': 3,
        'failedCount': 0,
        'results': [{'status': 'Created', 'code': 201}, {'status': 'Error', 'code': 400}, {'status': 'Updated'}],
    }

    chunk = chunk_from_207_body(SPEC, 207, body)

    assert (chunk.success_count, chunk.failed_count) == (2, 1)


@pytest.mark.parametrize(
    ('result', 'failed'),
    [
        ({'status': 'Created', 'code': 201}, False),
        ({'status': 'Success'}, False),
        ({'status': 'Error'}, True),
        ({'status': 'Created', 'code': 409}, True),
        ({'status': 'Created', 'errors': [{'name': 'E'}]}, True),
        ({'status': 'ChunkFailed', 'code': 0}, True),
        ({'status': 'Error', 'code': 201}, True),
    ],
)
def test_a_record_result_reads_as_failed_by_its_status_errors_or_code(result: dict[str, Any], failed: bool) -> None:
    spec = ChunkSpec(index=0, offset=0, records=[{'id': 'a'}])

    chunk = chunk_from_207_body(spec, 207, {'results': [result]})

    assert chunk.failed_count == (1 if failed else 0)
    assert chunk.success_count == (0 if failed else 1)


@pytest.mark.parametrize('body', [None, [], 'text', {}, {'successCount': None, 'results': None}, {'results': 'x'}])
def test_body_that_is_not_an_envelope_is_a_chunk_failure_that_may_have_applied(body: Any) -> None:
    # A 2xx answer means the server took the request, so the records may be written; with no per-record
    # `results` nothing says which, and a clean reading would make `BatchWriteResult.ok` True.
    chunk = chunk_from_207_body(SPEC, 200, body)

    assert chunk.is_chunk_failure and chunk.may_have_applied
    assert (chunk.count, chunk.http_status, chunk.success_count, chunk.failed_count) == (3, 200, 0, 3)
    assert [result['mayHaveApplied'] for result in chunk.results] == [True, True, True]
    assert 'not a 207 envelope' in chunk.error_message


def test_an_envelope_with_an_empty_results_list_for_records_is_a_failure_that_may_have_applied() -> None:
    # A 2xx with no per-record result says nothing about which records were written.
    chunk = chunk_from_207_body(SPEC, 207, {'successCount': 0, 'failedCount': 0, 'results': []})

    assert chunk.is_chunk_failure and chunk.may_have_applied
    assert [result['mayHaveApplied'] for result in chunk.results] == [True, True, True]
    assert '0 results for 3 records' in chunk.error_message


def test_an_empty_results_list_for_an_empty_chunk_is_read() -> None:
    # `_request_batched` refuses an empty `data`, so no chunk it sends is empty; the parser still reads the
    # one envelope that matches an empty chunk.
    empty_spec = ChunkSpec(index=0, offset=0, records=[])

    chunk = chunk_from_207_body(empty_spec, 207, {'successCount': 0, 'failedCount': 0, 'results': []})

    assert not chunk.is_chunk_failure
    assert chunk.results == []


def test_a_results_list_whose_length_differs_from_the_records_is_a_failure_that_may_have_applied() -> None:
    spec = ChunkSpec(index=1, offset=25, records=[{'id': str(i)} for i in range(25)])
    body = {'successCount': 3, 'failedCount': 0, 'results': [{'status': 'Created'}] * 3}

    chunk = chunk_from_207_body(spec, 207, body)

    assert chunk.is_chunk_failure and chunk.may_have_applied
    assert (chunk.count, chunk.failed_count, len(chunk.results)) == (25, 25, 25)
    assert all(result['status'] == 'ChunkFailed' for result in chunk.results)
    assert '3 results for 25 records' in chunk.error_message


@pytest.mark.parametrize('status', [200, 207])
@pytest.mark.parametrize(
    ('records', 'body'),
    [
        (SPEC.records, None),
        (SPEC.records, {'results': 'x'}),
        (SPEC.records, {'results': [{'status': 'Created'}]}),
        (SPEC.records[:1], {'results': ['not an object']}),
    ],
)
def test_no_placeholder_from_a_2xx_answer_carries_a_2xx_code(
    status: int, records: list[dict[str, Any]], body: Any
) -> None:
    # A 2xx `code` reads as a success to a caller that checks `code` alone; the placeholder is a failure.
    spec = ChunkSpec(index=0, offset=0, records=cast('Any', records))

    chunk = chunk_from_207_body(spec, status, body)

    assert chunk.results and all(result['code'] == 0 for result in chunk.results)


@pytest.mark.parametrize(
    ('results', 'may_have_applied'),
    [
        ([{'status': 'Created'}, {'status': 'Created'}, {'status': 'Created'}], False),
        ([{'status': 'Created'}, 'not an object', {'status': 'Created'}], True),
        ([{'status': 'Created'}, {'status': 'Error', 'mayHaveApplied': True}, {'status': 'Created'}], True),
        ([{'status': 'Created'}, {'status': 'Error', 'mayHaveApplied': False}, {'status': 'Created'}], False),
        ([{'status': 'Created'}, {'status': 'Error', 'mayHaveApplied': 'yes'}, {'status': 'Created'}], False),
    ],
)
def test_a_chunk_may_have_applied_when_any_record_result_may_have(results: list[Any], may_have_applied: bool) -> None:
    chunk = chunk_from_207_body(SPEC, 207, {'results': results})

    assert chunk.may_have_applied is may_have_applied
    assert not chunk.is_chunk_failure


@pytest.mark.parametrize(
    ('envelope_failed_count', 'counts'),
    [(2, (1, 2)), (0, (2, 1)), (True, (2, 1)), ('3', (2, 1)), (None, (2, 1)), (3, (0, 3)), (5, (0, 5))],
)
def test_the_failed_count_is_the_larger_of_the_results_and_the_envelopes_int_claim(
    envelope_failed_count: Any, counts: tuple[int, int]
) -> None:
    body = {
        'failedCount': envelope_failed_count,
        'results': [{'status': 'Created'}, {'status': 'Error'}, {'status': 'Updated'}],
    }

    chunk = chunk_from_207_body(SPEC, 207, body)

    assert (chunk.success_count, chunk.failed_count) == counts


@pytest.mark.parametrize('status', [0, 400, 500])
def test_a_chunk_with_an_error_status_is_a_failure_even_with_no_message(status: int) -> None:
    chunk = BatchChunk(index=0, offset=0, count=1, http_status=status)

    assert chunk.is_chunk_failure


def test_a_chunk_with_a_success_status_and_no_message_is_not_a_failure() -> None:
    assert not BatchChunk(index=0, offset=0, count=1, http_status=207).is_chunk_failure


def test_whole_chunk_failure_placeholders_share_no_nested_list() -> None:
    chunk = _whole_chunk_failure(SPEC, http_status=500, error_message='boom', may_have_applied=True)

    first_errors = chunk.results[0]['errors']
    second_errors = chunk.results[1]['errors']
    assert isinstance(first_errors, list) and isinstance(second_errors, list)
    assert first_errors is not second_errors
    assert first_errors[0] is not second_errors[0]


def test_whole_chunk_failure_has_one_placeholder_per_record() -> None:
    chunk = _whole_chunk_failure(SPEC, http_status=502, error_message='boom', may_have_applied=True)

    assert (chunk.index, chunk.offset, chunk.count, chunk.failed_count) == (2, 10, 3, 3)
    assert chunk.is_chunk_failure and chunk.may_have_applied
    assert len(chunk.results) == 3
    assert chunk.results[0] == {
        'status': 'ChunkFailed',
        'code': 502,
        'errors': [{'name': 'ChunkFailed', 'message': 'boom'}],
        'mayHaveApplied': True,
    }
    assert chunk.results[0] is not chunk.results[1]
