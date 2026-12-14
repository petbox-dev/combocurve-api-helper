"""Inventory plans: verb, url, query, body and result of each method. No live API."""

import time
from typing import Any

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper.base import Item, ItemList
from combocurve_api_helper.inventory_plans import PROMOTE_WELL_LIMIT, WRITE_CHUNKSIZE, InventoryPlans
from tests.http_fakes import V1, FakeResponse, StubAuth, install_recording_transport, install_responding_transport

PROJECT_ID = '000000000000000000000001'
PLAN_ID = '000000000000000000000002'
JOB_ID = '000000000000000000000003'
PLANS_URL = f'{V1}/projects/{PROJECT_ID}/inventory/plans'
PLAN_URL = f'{PLANS_URL}/{PLAN_ID}'
PROMOTE_URL = f'{PLAN_URL}/promote-wells'
WRITE_RESPONSE = {'generalErrors': [], 'results': [], 'failedCount': 0, 'successCount': 1}


def _api() -> InventoryPlans:
    return InventoryPlans(auth=StubAuth())


def _plans(count: int, start: int = 0) -> ItemList:
    return [{'id': f'{start + index:024d}', 'name': f'Sample Plan {start + index}'} for index in range(count)]


def test_urls() -> None:
    api = _api()
    assert api.get_project_inventory_plans_url(PROJECT_ID) == PLANS_URL
    assert api.get_project_inventory_plans_url(PROJECT_ID, {'name': 'Sample Plan A', 'sort': '-name'}) == (
        f'{PLANS_URL}?name=Sample%20Plan%20A&sort=-name'
    )
    assert api.get_project_inventory_plan_by_id_url(PROJECT_ID, PLAN_ID) == PLAN_URL
    assert api.get_project_inventory_plan_promote_wells_url(PROJECT_ID, PLAN_ID) == PROMOTE_URL
    assert api.get_project_inventory_plan_promote_wells_job_url(PROJECT_ID, PLAN_ID, JOB_ID) == (
        f'{PROMOTE_URL}/{JOB_ID}'
    )


def test_count_sends_head_and_reads_the_header(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(200, headers={'X-Query-Count': '7'}))
    assert _api().count_project_inventory_plans(PROJECT_ID, {'enabled': 'true'}) == 7
    [call] = recorder.calls
    assert (call.method, call.url) == ('HEAD', f'{PLANS_URL}?enabled=true')


def test_list_follows_every_cursor_page_in_api_order(monkeypatch: MonkeyPatch) -> None:
    first, second = _plans(2, 5), _plans(1, 1)
    # The server's Link names its internal host: only its path and query are used.
    next_link = (
        f'<https://internal.example.invalid/v1/projects/{PROJECT_ID}/inventory/plans?cursor=abc&take=25>; rel="next"'
    )
    recorder = install_recording_transport(
        monkeypatch, FakeResponse(200, first, headers={'Link': next_link}), FakeResponse(200, second)
    )
    plans = _api().get_project_inventory_plans(PROJECT_ID)
    assert plans == first + second
    assert [call.url for call in recorder.calls] == [PLANS_URL, f'{PLANS_URL}?cursor=abc&take=25']
    assert recorder.calls[0].params is None


def test_list_sends_the_filters_the_caller_gave_including_skip(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(200, _plans(1)))
    _api().get_project_inventory_plans(PROJECT_ID, {'skip': 5, 'take': 10})
    [call] = recorder.calls
    assert call.url == f'{PLANS_URL}?skip=5&take=10'


@pytest.mark.parametrize(
    ('method_name', 'verb'),
    [('post_project_inventory_plans', 'POST'), ('put_project_inventory_plans', 'PUT')],
)
def test_create_and_replace_send_one_request_for_500_records(
    monkeypatch: MonkeyPatch, method_name: str, verb: str
) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(207, WRITE_RESPONSE))
    records: ItemList = [{'name': f'Sample Plan {index}'} for index in range(WRITE_CHUNKSIZE)]
    result = getattr(_api(), method_name)(PROJECT_ID, records)
    [call] = recorder.calls
    assert (call.method, call.url) == (verb, PLANS_URL)
    assert call.body == records
    assert result == [WRITE_RESPONSE]


@pytest.mark.parametrize('method_name', ['post_project_inventory_plans', 'put_project_inventory_plans'])
def test_writes_split_above_500_records(monkeypatch: MonkeyPatch, method_name: str) -> None:
    recorder = install_recording_transport(
        monkeypatch, FakeResponse(207, WRITE_RESPONSE), FakeResponse(207, WRITE_RESPONSE)
    )
    records: ItemList = [{'name': f'Sample Plan {index}'} for index in range(WRITE_CHUNKSIZE + 1)]
    result = getattr(_api(), method_name)(PROJECT_ID, records)
    assert [len(call.body) for call in recorder.calls] == [WRITE_CHUNKSIZE, 1]
    assert len(result) == 2


def test_patch_splits_above_500_records(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(
        monkeypatch, FakeResponse(207, WRITE_RESPONSE), FakeResponse(207, WRITE_RESPONSE)
    )
    records: ItemList = [
        {'id': f'{index:024x}', 'name': f'Sample Plan {index}'} for index in range(WRITE_CHUNKSIZE + 1)
    ]
    result = _api().patch_project_inventory_plans(PROJECT_ID, records)
    assert [(call.method, len(call.body)) for call in recorder.calls] == [('PATCH', WRITE_CHUNKSIZE), ('PATCH', 1)]
    assert len(result) == 2


def test_create_wraps_one_dict(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(207, WRITE_RESPONSE))
    _api().post_project_inventory_plans(PROJECT_ID, {'name': 'Sample Plan A', 'color': '#ff0000'})
    assert recorder.calls[0].body == [{'name': 'Sample Plan A', 'color': '#ff0000'}]


def test_bulk_patch_sends_the_records(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(207, WRITE_RESPONSE))
    records: ItemList = [{'id': PLAN_ID, 'name': 'Sample Plan B', 'enabled': False}]
    assert _api().patch_project_inventory_plans(PROJECT_ID, records) == [WRITE_RESPONSE]
    [call] = recorder.calls
    assert (call.method, call.url, call.body) == ('PATCH', PLANS_URL, records)


@pytest.mark.parametrize('method_name', ['post_project_inventory_plans', 'put_project_inventory_plans'])
def test_writes_refuse_an_empty_list(monkeypatch: MonkeyPatch, method_name: str) -> None:
    recorder = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='at least one inventory plan'):
        getattr(_api(), method_name)(PROJECT_ID, [])
    assert recorder.calls == []


def test_bulk_patch_refuses_an_empty_list_and_a_record_without_an_id(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='at least one inventory plan'):
        _api().patch_project_inventory_plans(PROJECT_ID, [])
    with pytest.raises(ValueError, match='needs an id'):
        _api().patch_project_inventory_plans(PROJECT_ID, [{'name': 'Sample Plan A'}])
    with pytest.raises(ValueError, match='needs an id'):
        _api().patch_project_inventory_plans(PROJECT_ID, [{'id': ' ', 'name': 'Sample Plan A'}])
    assert recorder.calls == []


def test_by_id_get_and_patch(monkeypatch: MonkeyPatch) -> None:
    plan: Item = {'id': PLAN_ID, 'name': 'Sample Plan A', 'wells': []}
    result_object = {'status': 'ok', 'code': 200, 'id': PLAN_ID}
    recorder = install_recording_transport(monkeypatch, FakeResponse(200, plan), FakeResponse(200, result_object))
    api = _api()
    assert api.get_project_inventory_plan_by_id(PROJECT_ID, PLAN_ID) == plan
    assert api.patch_project_inventory_plan_by_id(PROJECT_ID, PLAN_ID, {'enabled': False}) == result_object
    assert [(call.method, call.url, call.body) for call in recorder.calls] == [
        ('GET', PLAN_URL, None),
        ('PATCH', PLAN_URL, {'enabled': False}),
    ]


def test_delete_by_id_sends_no_body_and_refuses_a_blank_id(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(204))
    _api().delete_project_inventory_plan_by_id(PROJECT_ID, PLAN_ID)
    [call] = recorder.calls
    assert (call.method, call.url, call.body) == ('DELETE', PLAN_URL, None)
    for blank in ('', ' '):
        with pytest.raises(ValueError, match='names no id'):
            _api().delete_project_inventory_plan_by_id(PROJECT_ID, blank)
    assert len(recorder.calls) == 1


def test_promote_sends_the_well_ids_and_returns_the_plan(monkeypatch: MonkeyPatch) -> None:
    answer = {'jobId': JOB_ID, 'willCreate': ['a'], 'willSkip': [{'wellId': 'b', 'reason': 'already promoted'}]}
    recorder = install_recording_transport(monkeypatch, FakeResponse(202, answer))
    assert _api().post_project_inventory_plan_promote_wells(PROJECT_ID, PLAN_ID, [' a ', 'b']) == answer
    [call] = recorder.calls
    assert (call.method, call.url, call.body) == ('POST', PROMOTE_URL, {'wellIds': ['a', 'b']})


@pytest.mark.parametrize('well_ids', [[], [''], 'abc'])
def test_promote_refuses_bad_ids_before_sending(monkeypatch: MonkeyPatch, well_ids: Any) -> None:
    recorder = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='well_ids'):
        _api().post_project_inventory_plan_promote_wells(PROJECT_ID, PLAN_ID, well_ids)
    assert recorder.calls == []


def test_promote_refuses_more_than_1000_wells(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch)
    well_ids = [f'{index:024d}' for index in range(PROMOTE_WELL_LIMIT + 1)]
    with pytest.raises(ValueError, match='at most 1000'):
        _api().post_project_inventory_plan_promote_wells(PROJECT_ID, PLAN_ID, well_ids)
    assert recorder.calls == []


def test_job_read_and_wait_poll_until_final(monkeypatch: MonkeyPatch) -> None:
    states = iter(['pending', 'running', 'successful'])
    recorder = install_responding_transport(
        monkeypatch, lambda call: FakeResponse(200, {'jobId': JOB_ID, 'status': next(states)})
    )
    monkeypatch.setattr(time, 'sleep', lambda seconds: None)
    job = _api().wait_for_project_inventory_plan_promote_wells_job(PROJECT_ID, PLAN_ID, JOB_ID)
    assert job['status'] == 'successful'
    assert [(call.method, call.url) for call in recorder.calls] == [('GET', f'{PROMOTE_URL}/{JOB_ID}')] * 3


def test_wait_raises_at_the_timeout(monkeypatch: MonkeyPatch) -> None:
    install_responding_transport(monkeypatch, lambda call: FakeResponse(200, {'status': 'running'}))
    monkeypatch.setattr(time, 'sleep', lambda seconds: None)
    with pytest.raises(TimeoutError):
        _api().wait_for_project_inventory_plan_promote_wells_job(
            PROJECT_ID, PLAN_ID, JOB_ID, timeout_seconds=0.0, poll_seconds=1.0
        )
