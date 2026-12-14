"""Deprecated v1 type-curve behavior on the v2 routes. No network."""

import copy
import json
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
import requests
from pytest import MonkeyPatch

from combocurve_api_helper import ComboCurveAuthError
from tests.http_fakes import (
    V1,
    V2,
    FakeResponse,
    RecordedCall,
    StubAuth,
    install_recording_transport,
    install_responding_transport,
    make_offline_api,
)

if TYPE_CHECKING:
    from combocurve_api_helper.base import Item, WriteError

FIXTURES = Path(__file__).parent / 'fixtures'
PROJECT_ID = '000000000000000000000001'
TYPE_CURVE_ID = '000000000000000000000002'
FORECAST_ID = '000000000000000000000004'
V1_TABLE_ID = 'aaaaaaaaaaaabbbbbbbbbbbb'
BASE = f'{V2}/projects/{PROJECT_ID}/type-curves'


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding='utf8'))


def test_monthly_fits_wrapper_returns_the_v1_rows(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, load('paired_v2_monthly_volumes.json')))

    with pytest.warns(DeprecationWarning, match=r'get_type_curve_monthly_fits.*2027-01-31'):
        rows = make_offline_api().get_type_curve_monthly_fits(PROJECT_ID, TYPE_CURVE_ID)

    assert rows == load('paired_v1_monthly_fits.json')
    assert transport.calls[0].params == {'resolution': 'monthly', 'take': 2500}


def test_daily_fits_wrapper_asks_for_daily(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    with pytest.warns(DeprecationWarning, match='get_type_curve_daily_fits'):
        make_offline_api().get_type_curve_daily_fits(PROJECT_ID, TYPE_CURVE_ID)

    assert transport.calls[0].params['resolution'] == 'daily'


def test_representative_wells_wrapper_joins_wells_and_outputs(monkeypatch: MonkeyPatch) -> None:
    wells = [
        {
            'id': f'00000000000000000000001{i}',
            'wellName': f'Sample Well {i}',
            'excluded': False,
            'perfLateralLength': 1000,
        }
        for i in range(2)
    ]
    outputs = [
        {
            'well': wells[0]['id'],
            'phase': 'oil',
            'forecastType': 'rate',
            'forecastSubType': 'automatic',
            'data_freq': 'monthly',
            'best': {'eur': 5000.0},
        }
    ]
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, {'id': TYPE_CURVE_ID, 'forecast': FORECAST_ID, 'forecastSeries': 'best'}),
        FakeResponse(200, wells),
        FakeResponse(200, outputs),
    )

    with pytest.warns(DeprecationWarning, match='get_type_curve_representative_fits'):
        rows = make_offline_api().get_type_curve_representative_fits(PROJECT_ID, TYPE_CURVE_ID)

    outputs_call = transport.calls[2]
    assert outputs_call.url == (
        f'{V1}/projects/{PROJECT_ID}/forecasts/{FORECAST_ID}/outputs?well={wells[0]["id"]}&well={wells[1]["id"]}'
    )
    assert [row['wellName'] for row in rows] == ['Sample Well 0', 'Sample Well 1']
    assert cast('Any', rows[0]['oil'])['eur'] == 5.0
    assert cast('Any', rows[1]['oil'])['forecastType'] == 'not_forecasted'


def test_post_without_v1_fields_is_the_native_batch_with_no_warning(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch, FakeResponse(207, {'successCount': 1, 'failedCount': 0, 'results': []})
    )

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        make_offline_api().post_type_curves(PROJECT_ID, [{'name': 'Sample'}])

    assert transport.calls[0].url == f'{BASE}/batch'


def test_post_with_v1_fits_creates_then_writes_fits(monkeypatch: MonkeyPatch) -> None:
    record = load('v1_type_curve_ratio_linear.json')
    del record['id'], record['createdAt'], record['updatedAt']
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(
            207,
            {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'Created', 'code': 201, 'id': TYPE_CURVE_ID}]},
        ),
        FakeResponse(200, {'gas': {}}),
    )

    with pytest.warns(DeprecationWarning, match='post_type_curves'):
        envelopes = make_offline_api().post_type_curves(PROJECT_ID, [record])

    create, fits = transport.calls
    assert create.url == f'{BASE}/batch'
    assert 'fits' not in create.body[0] and 'regressionType' not in create.body[0]
    assert (fits.method, fits.url) == ('PUT', f'{BASE}/{TYPE_CURVE_ID}/fits')
    assert fits.body['gas']['fitType'] == 'ratio'
    assert envelopes == [
        {
            'successCount': 1,
            'failedCount': 0,
            'generalErrors': [],
            'results': [{'status': 'Created', 'code': 201, 'id': TYPE_CURVE_ID}],
        }
    ]


def test_a_failed_fits_write_becomes_a_failed_result(monkeypatch: MonkeyPatch) -> None:
    record = load('v1_type_curve_ratio_linear.json')
    install_recording_transport(
        monkeypatch,
        FakeResponse(
            207,
            {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'Created', 'code': 201, 'id': TYPE_CURVE_ID}]},
        ),
        FakeResponse(400, {'name': 'ValidationError', 'message': 'bad segment'}),
    )

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().post_type_curves(PROJECT_ID, [record])

    result = envelopes[0]['results'][0]
    assert (result['status'], result['code'], result['id']) == ('Error', 400, TYPE_CURVE_ID)
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (0, 1)


def test_post_with_only_v1_normalizations_strips_them_and_warns(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(
            207,
            {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'Created', 'code': 201, 'id': TYPE_CURVE_ID}]},
        ),
    )

    with pytest.warns(DeprecationWarning, match='post_type_curves'):
        make_offline_api().post_type_curves(PROJECT_ID, [{'name': 'Sample', 'normalizations': []}])

    assert len(transport.calls) == 1
    assert transport.calls[0].body == [{'name': 'Sample'}]


@pytest.mark.parametrize('result_count', [1, 3])
def test_an_envelope_whose_results_differ_in_length_from_the_records_pairs_none_of_them(
    monkeypatch: MonkeyPatch, result_count: int
) -> None:
    # 1 (or 3) results for 2 records says nothing about which record each answers: as in `_batch`, every record
    # of the request may have been applied, and none is read as created (so no fits are written for it).
    record = load('v1_type_curve_ratio_linear.json')
    created = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(result_count)]
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(207, {'successCount': result_count, 'failedCount': 0, 'results': created}),
        FakeResponse(200, {'gas': {}}),
    )

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().post_type_curves(PROJECT_ID, [record, copy.deepcopy(record)])

    results = cast('Any', envelopes[0]['results'])
    assert len(results) == 2
    for position, result in enumerate(results):
        assert (result['status'], result['code'], result['mayHaveApplied']) == ('Error', 0, True)
        assert 'could not be paired' in result['errors'][0]['message']
        assert result['errors'][0]['location'] == f'[{position}]'
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (0, 2)
    assert [call.method for call in transport.calls] == ['POST']


def test_a_short_envelope_marks_only_the_records_of_its_own_request(monkeypatch: MonkeyPatch) -> None:
    # 101 creates go as requests of 100 and 1: the first envelope pairs, the second has 2 results for 1 record.
    first_results = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(100)]
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, []),
        FakeResponse(207, {'successCount': 100, 'failedCount': 0, 'results': first_results}),
        FakeResponse(207, {'successCount': 2, 'failedCount': 0, 'results': first_results[:2]}),
    )
    records: list[dict[str, Any]] = [{'name': f'Sample Type Curve {i}'} for i in range(101)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    results = cast('Any', envelopes[0]['results'])
    assert results[:100] == first_results
    assert (results[100]['code'], results[100]['mayHaveApplied']) == (0, True)
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (100, 1)


def test_a_patch_whose_auth_fetch_fails_keeps_the_created_record_and_was_not_sent(monkeypatch: MonkeyPatch) -> None:
    # The third header fetch (GET, POST, then PATCH) raises: the PATCH was never sent, so it was not applied.
    created = {'status': 'Created', 'code': 201, 'id': '000000000000000000000009'}

    class AuthFailingOnThirdFetch(StubAuth):
        def get_auth_headers(self) -> dict[str, str]:
            headers = super().get_auth_headers()
            if self.fetches == 3:
                raise ComboCurveAuthError('token refused')
            return headers

    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'id': TYPE_CURVE_ID, 'name': 'Existing'}]),
        FakeResponse(207, {'successCount': 1, 'failedCount': 0, 'results': [created]}),
    )

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api(AuthFailingOnThirdFetch()).put_type_curves(
            PROJECT_ID, [{'name': 'Existing'}, {'name': 'New'}]
        )

    assert [call.method for call in transport.calls] == ['GET', 'POST']
    results = cast('Any', envelopes[0]['results'])
    assert results[1] == created
    assert (results[0]['status'], results[0]['mayHaveApplied']) == ('Error', False)
    assert 'ComboCurveAuthError' in results[0]['errors'][0]['message']
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (1, 1)


def test_a_patch_that_raises_a_non_requests_error_after_its_send_may_have_applied(monkeypatch: MonkeyPatch) -> None:
    created = {'status': 'Created', 'code': 201, 'id': '000000000000000000000009'}

    def respond(call: RecordedCall) -> FakeResponse:
        if call.method == 'GET':
            return FakeResponse(200, [{'id': TYPE_CURVE_ID, 'name': 'Existing'}])
        if call.method == 'POST':
            return FakeResponse(207, {'successCount': 1, 'failedCount': 0, 'results': [created]})
        raise ComboCurveAuthError('refused while sending')

    install_responding_transport(monkeypatch, respond)

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, [{'name': 'Existing'}, {'name': 'New'}])

    results = cast('Any', envelopes[0]['results'])
    assert results[1] == created
    assert (results[0]['status'], results[0]['code'], results[0]['mayHaveApplied']) == ('Error', 0, True)
    assert results[0]['errors'][0]['name'] == 'PatchError'


def test_put_type_curves_patches_existing_names_and_posts_new_ones(monkeypatch: MonkeyPatch) -> None:
    existing = {'id': TYPE_CURVE_ID, 'name': 'Existing'}
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [existing]),
        FakeResponse(
            207,
            {
                'successCount': 1,
                'failedCount': 0,
                'results': [{'status': 'Created', 'code': 201, 'id': '000000000000000000000009'}],
            },
        ),
        FakeResponse(
            207, {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'OK', 'code': 200, 'id': TYPE_CURVE_ID}]}
        ),
    )

    with pytest.warns(DeprecationWarning, match='put_type_curves'):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, [{'name': 'Existing'}, {'name': 'New'}])

    assert [(call.method, call.url) for call in transport.calls] == [
        ('GET', BASE),
        ('POST', f'{BASE}/batch'),
        ('PATCH', f'{BASE}/batch'),
    ]
    assert transport.calls[2].body == [{'name': 'Existing', 'id': TYPE_CURVE_ID}]
    assert [result['id'] for result in envelopes[0]['results']] == [TYPE_CURVE_ID, '000000000000000000000009']


def test_a_failed_patch_stage_still_writes_the_fits_of_created_records(monkeypatch: MonkeyPatch) -> None:
    created_id = '000000000000000000000009'
    record = load('v1_type_curve_ratio_linear.json')
    record['name'] = 'New'
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'id': TYPE_CURVE_ID, 'name': 'Existing'}]),
        FakeResponse(
            207,
            {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'Created', 'code': 201, 'id': created_id}]},
        ),
        FakeResponse(400, {'name': 'ValidationError', 'message': 'bad patch'}),
        FakeResponse(200, {'gas': {}}),
    )

    with pytest.warns(DeprecationWarning, match='put_type_curves'):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, [{'name': 'Existing'}, record])

    assert [(call.method, call.url) for call in transport.calls][-1] == ('PUT', f'{BASE}/{created_id}/fits')
    results = cast('Any', envelopes[0]['results'])
    assert results[1]['code'] == 201
    assert (results[0]['status'], results[0]['code']) == ('Error', 400)
    assert results[0]['errors'][0]['name'] == 'PatchError'
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (1, 1)


def test_a_connection_failure_in_the_create_stage_marks_the_results_as_maybe_applied(
    monkeypatch: MonkeyPatch,
) -> None:
    def refuse(call: RecordedCall) -> FakeResponse:
        raise requests.ConnectionError('reset')

    install_responding_transport(monkeypatch, refuse)

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().post_type_curves(PROJECT_ID, [load('v1_type_curve_ratio_linear.json')])

    result = envelopes[0]['results'][0]
    assert (result['status'], result['code']) == ('Error', 0)
    assert result['mayHaveApplied'] is True
    assert envelopes[0]['failedCount'] == 1


def test_put_type_curves_refuses_an_empty_list_before_any_request(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='at least one'), warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        make_offline_api().put_type_curves(PROJECT_ID, [])

    assert transport.calls == []


@pytest.mark.parametrize(('status', 'may_have_applied'), [(500, True), (502, True), (400, False), (409, False)])
def test_a_stage_status_failure_says_whether_the_write_may_have_applied(
    monkeypatch: MonkeyPatch, status: int, may_have_applied: bool
) -> None:
    # Matches the batched writes: a 5xx on a write may have been applied; a 4xx is a refusal.
    install_recording_transport(
        monkeypatch, FakeResponse(200, []), FakeResponse(status, {'name': 'E', 'message': 'failed'})
    )

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, [{'name': 'New'}])

    result = envelopes[0]['results'][0]
    assert (result['status'], result['code']) == ('Error', status)
    assert result['mayHaveApplied'] is may_have_applied


def test_a_split_create_that_fails_later_keeps_the_results_of_the_earlier_request(monkeypatch: MonkeyPatch) -> None:
    # 201 records go as requests of 100: the first is answered, the second gets a 500, the third is never sent.
    first_results = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(100)]
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, []),
        FakeResponse(207, {'successCount': 100, 'failedCount': 0, 'results': first_results}),
        FakeResponse(500, {'name': 'E', 'message': 'failed'}),
    )
    records: list[dict[str, Any]] = [{'name': f'Sample Type Curve {i}'} for i in range(201)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    assert [call.method for call in transport.calls] == ['GET', 'POST', 'POST']
    results = cast('Any', envelopes[0]['results'])
    assert results[:100] == first_results
    assert all(result['code'] == 500 and result['mayHaveApplied'] is True for result in results[100:200])
    assert results[200]['mayHaveApplied'] is False
    assert 'not sent' in results[200]['errors'][0]['message']
    assert 'not sent' not in results[150]['errors'][0]['message']
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (100, 101)


def test_a_split_create_that_fails_later_with_an_error_that_is_not_a_requests_error_keeps_the_earlier_results(
    monkeypatch: MonkeyPatch,
) -> None:
    # The split write raises a `PartialWriteError` of whatever type failed; one that is not a `requests` error
    # must not escape and lose the results of the request that was answered.
    first_results = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(100)]
    posts = 0

    def respond(call: RecordedCall) -> FakeResponse:
        nonlocal posts
        if call.method == 'GET':
            return FakeResponse(200, [])
        posts += 1
        if posts == 1:
            return FakeResponse(207, {'successCount': 100, 'failedCount': 0, 'results': first_results})
        raise RuntimeError('the transport failed')

    install_responding_transport(monkeypatch, respond)
    records: list[dict[str, Any]] = [{'name': f'Sample Type Curve {i}'} for i in range(201)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    results = cast('Any', envelopes[0]['results'])
    assert results[:100] == first_results
    assert all(result['mayHaveApplied'] is True for result in results[100:200])
    assert 'RuntimeError' in results[100]['errors'][0]['message']
    assert results[200]['mayHaveApplied'] is False
    assert 'not sent' in results[200]['errors'][0]['message']


def test_a_split_create_in_a_mixed_put_places_each_result_at_its_input_position(monkeypatch: MonkeyPatch) -> None:
    # Position 0 is an update and 1 to 201 are creates: the create stage's `records_applied` counts within its own
    # 201 records, and its results go back to input positions 1 to 201.
    first_results = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(100)]
    patched = {'status': 'OK', 'code': 200, 'id': TYPE_CURVE_ID}
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'id': TYPE_CURVE_ID, 'name': 'Existing'}]),
        FakeResponse(207, {'successCount': 100, 'failedCount': 0, 'results': first_results}),
        FakeResponse(500, {'name': 'E', 'message': 'failed'}),
        FakeResponse(207, {'successCount': 1, 'failedCount': 0, 'results': [patched]}),
    )
    records: list[dict[str, Any]] = [{'name': 'Existing'}] + [{'name': f'Sample Type Curve {i}'} for i in range(201)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    results = cast('Any', envelopes[0]['results'])
    assert len(results) == 202
    assert results[0] == patched
    assert results[1:101] == first_results
    assert all(result['code'] == 500 and result['mayHaveApplied'] is True for result in results[101:201])
    assert results[101]['errors'][0]['location'] == '[101]'
    assert results[201]['mayHaveApplied'] is False
    assert results[201]['errors'][0]['location'] == '[201]'


def test_records_from_the_first_unreadable_envelope_on_may_have_applied(monkeypatch: MonkeyPatch) -> None:
    # The first request is answered with a body that is not JSON, the second with a readable envelope, and the
    # third fails: nothing says which of the first 200 records the server wrote, so each may have been applied.
    second_results = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(100)]
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, []),
        FakeResponse(207, text='<html>ok</html>'),
        FakeResponse(207, {'successCount': 100, 'failedCount': 0, 'results': second_results}),
        FakeResponse(400, {'name': 'E', 'message': 'refused'}),
    )
    records: list[dict[str, Any]] = [{'name': f'Sample Type Curve {i}'} for i in range(301)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    results = cast('Any', envelopes[0]['results'])
    assert all(result['mayHaveApplied'] is True for result in results[:200])
    assert all(result['status'] == 'Error' for result in results[:200])
    assert 'unreadable' in results[0]['errors'][0]['message']
    assert all(result['code'] == 400 and result['mayHaveApplied'] is False for result in results[200:300])
    assert results[300]['mayHaveApplied'] is False
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (0, 301)


def test_a_first_request_that_fails_leaves_the_later_records_not_sent(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(200, []), FakeResponse(502, {'name': 'E', 'message': 'x'}))
    records: list[dict[str, Any]] = [{'name': f'Sample Type Curve {i}'} for i in range(150)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    results = cast('Any', envelopes[0]['results'])
    assert all(result['code'] == 502 and result['mayHaveApplied'] is True for result in results[:100])
    assert all(result['mayHaveApplied'] is False for result in results[100:])
    assert all('not sent' in result['errors'][0]['message'] for result in results[100:])


def test_responses_that_are_not_one_per_request_are_all_read_as_unreadable() -> None:
    # A `Link` page of a write gives two responses for one request: no response can be paired with its records.
    from combocurve_api_helper.type_curves_v1_compatibility import _place_stage_responses

    envelope = {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'Created', 'code': 201}]}
    responses = cast('Any', [FakeResponse(207, envelope), FakeResponse(207, envelope)])
    results: list[Item | None] = [None, None]
    general_errors: list[WriteError] = []

    _place_stage_responses(responses, [0, 1], 'Create', results, general_errors)

    assert all(result is not None and result['mayHaveApplied'] is True for result in results)


def test_a_readable_envelope_before_an_unreadable_one_is_kept(monkeypatch: MonkeyPatch) -> None:
    first_results = [{'status': 'Created', 'code': 201, 'id': f'{i:024d}'} for i in range(100)]
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, []),
        FakeResponse(207, {'successCount': 100, 'failedCount': 0, 'results': first_results}),
        FakeResponse(207, text=''),
        FakeResponse(500, {'name': 'E', 'message': 'failed'}),
    )
    records: list[dict[str, Any]] = [{'name': f'Sample Type Curve {i}'} for i in range(250)]

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, records)

    results = cast('Any', envelopes[0]['results'])
    assert results[:100] == first_results
    assert all(result['mayHaveApplied'] is True for result in results[100:250])
    assert 'unreadable' in results[100]['errors'][0]['message']


def test_a_patch_result_without_an_id_writes_fits_to_the_body_id(monkeypatch: MonkeyPatch) -> None:
    record = load('v1_type_curve_ratio_linear.json')
    record['name'] = 'Existing'
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'id': TYPE_CURVE_ID, 'name': 'Existing'}]),
        FakeResponse(207, {'successCount': 1, 'failedCount': 0, 'results': [{'status': 'OK', 'code': 204}]}),
        FakeResponse(200, {'gas': {}}),
    )

    with pytest.warns(DeprecationWarning):
        envelopes = make_offline_api().put_type_curves(PROJECT_ID, [record])

    assert (transport.calls[-1].method, transport.calls[-1].url) == ('PUT', f'{BASE}/{TYPE_CURVE_ID}/fits')
    assert (envelopes[0]['successCount'], envelopes[0]['failedCount']) == (1, 0)


def test_a_lookup_table_404_with_another_error_name_does_not_fall_back(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(404, {'name': 'ProjectNotFoundError'}))

    with pytest.raises(requests.HTTPError):
        make_offline_api().get_type_curve_lookup_table_by_id(PROJECT_ID, V1_TABLE_ID)

    assert len(transport.calls) == 1


def test_delete_falls_back_when_the_server_answers_lookup_table_not_found(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(404, {'name': 'LookupTableNotFoundError'}),
        FakeResponse(204, None, headers={'X-Delete-Count': '1'}),
    )

    with pytest.warns(DeprecationWarning, match='lookup-table id'):
        headers = make_offline_api().delete_type_curve_lookup_table_by_id(PROJECT_ID, V1_TABLE_ID)

    assert headers['X-Delete-Count'] == '1'
    assert transport.calls[1].url.endswith('/lookup-tables/bbbbbbbbbbbbaaaaaaaaaaaa')


def test_v1_lookup_table_fields_are_translated(monkeypatch: MonkeyPatch) -> None:
    table = load('v1_lookup_table_per_phase.json')
    table['rules'] = [rule for rule in table['rules'] if rule['filter'][0]['value'] != 'NM']
    transport = install_recording_transport(monkeypatch, FakeResponse(201, {}))

    with pytest.warns(DeprecationWarning, match='post_type_curve_lookup_table'):
        make_offline_api().post_type_curve_lookup_table(PROJECT_ID, table)

    sent_rules = transport.calls[0].body['rules']
    assert all('phase' not in rule and 'riskFactorOil' not in rule for rule in sent_rules)


def test_v1_lookup_table_id_falls_back_to_the_swapped_id(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(404, {'name': 'LookupTableNotFoundError'}),
        FakeResponse(200, {'id': 'bbbbbbbbbbbbaaaaaaaaaaaa'}),
    )

    with pytest.warns(DeprecationWarning, match='lookup-table id'):
        table = make_offline_api().get_type_curve_lookup_table_by_id(PROJECT_ID, V1_TABLE_ID)

    assert transport.calls[1].url.endswith('/lookup-tables/bbbbbbbbbbbbaaaaaaaaaaaa')
    assert table['id'] == 'bbbbbbbbbbbbaaaaaaaaaaaa'


def test_v1_lookup_table_id_fallback_on_delete_when_nothing_matched(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(204, None, headers={'X-Delete-Count': '0'}),
        FakeResponse(204, None, headers={'X-Delete-Count': '1'}),
    )

    with pytest.warns(DeprecationWarning):
        headers = make_offline_api().delete_type_curve_lookup_table_by_id(PROJECT_ID, V1_TABLE_ID)

    assert headers['X-Delete-Count'] == '1'
    assert len(transport.calls) == 2


def test_a_missing_id_raises_after_one_fallback(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(
        monkeypatch,
        FakeResponse(404, {'name': 'LookupTableNotFoundError'}),
        FakeResponse(404, {'name': 'LookupTableNotFoundError'}),
    )

    with pytest.raises(requests.HTTPError):
        make_offline_api().get_type_curve_lookup_table_by_id(PROJECT_ID, V1_TABLE_ID)


def test_conversions_are_exported_from_the_package() -> None:
    import combocurve_api_helper

    assert callable(combocurve_api_helper.fits_for_put)
    assert callable(combocurve_api_helper.normalization_for_put)
