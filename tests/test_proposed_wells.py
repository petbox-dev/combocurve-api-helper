"""Proposed wells of a project's inventory: verb, url, query, body, batching and delete guards. No live API."""

from typing import Any

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper.base import Item, ItemList
from combocurve_api_helper.proposed_wells import GET_LIMIT, WRITE_LIMIT, ProposedWells
from tests.http_fakes import (
    V1,
    FakeResponse,
    RecordedCall,
    StubAuth,
    install_recording_transport,
    install_responding_transport,
)

PROJECT_ID = '000000000000000000000001'
PLAN_ID = '000000000000000000000002'
WELL_ID = '000000000000000000000004'
COLLECTION_URL = f'{V1}/projects/{PROJECT_ID}/inventory/proposed-wells'
BY_ID_URL = f'{COLLECTION_URL}/{WELL_ID}'
ENVELOPE = {'generalErrors': [], 'results': [], 'failedCount': 0, 'successCount': 1}
RESULT = {'status': 'success', 'code': 200, 'id': WELL_ID, 'chosenID': 'SAMPLE-1', 'dataSource': 'other'}


def _api() -> ProposedWells:
    return ProposedWells(auth=StubAuth())


def _records(count: int) -> ItemList:
    return [{'dataSource': 'other', 'chosenID': f'SAMPLE-{index}', 'planId': PLAN_ID} for index in range(count)]


def test_urls() -> None:
    api = _api()
    assert api.get_project_proposed_wells_url(PROJECT_ID) == COLLECTION_URL
    assert api.get_project_proposed_wells_url(PROJECT_ID, {'planId': PLAN_ID}) == f'{COLLECTION_URL}?planId={PLAN_ID}'
    assert api.get_project_proposed_well_by_id_url(PROJECT_ID, WELL_ID) == BY_ID_URL


def test_count_sends_head_with_the_filters(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(200, None, headers={'X-Query-Count': '12'}))
    count = _api().count_project_proposed_wells(PROJECT_ID, {'planId': PLAN_ID})
    assert recorder.methods_and_urls == [('HEAD', f'{COLLECTION_URL}?planId={PLAN_ID}')]
    assert count == 12


def test_list_takes_the_maximum_page_follows_links_and_keeps_api_order(monkeypatch: MonkeyPatch) -> None:
    next_page = f'{COLLECTION_URL}?cursor=abc&take={GET_LIMIT}'
    recorder = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'chosenID': 'b'}], headers={'Link': f'<{next_page}>;rel="next"'}),
        FakeResponse(200, [{'chosenID': 'a'}]),
    )
    listed = _api().get_project_proposed_wells(PROJECT_ID, {'state': 'TX'})
    assert [(call.url, call.params) for call in recorder.calls] == [
        (f'{COLLECTION_URL}?state=TX', {'take': GET_LIMIT}),
        (next_page, None),
    ]
    assert [item['chosenID'] for item in listed] == ['b', 'a']


@pytest.mark.parametrize('verb', ['post', 'put', 'patch'])
def test_bulk_write_splits_at_the_limit(monkeypatch: MonkeyPatch, verb: str) -> None:
    def respond(call: RecordedCall) -> FakeResponse:
        return FakeResponse(207, ENVELOPE)

    recorder = install_responding_transport(monkeypatch, respond)
    records = _records(WRITE_LIMIT + 1)
    envelopes = getattr(_api(), f'{verb}_project_proposed_wells')(PROJECT_ID, records)
    assert [(call.method, call.url, len(call.body)) for call in recorder.calls] == [
        (verb.upper(), COLLECTION_URL, WRITE_LIMIT),
        (verb.upper(), COLLECTION_URL, 1),
    ]
    assert len(envelopes) == 2


@pytest.mark.parametrize('verb', ['post', 'put', 'patch'])
def test_bulk_write_wraps_one_record_and_refuses_empty(monkeypatch: MonkeyPatch, verb: str) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE))
    method = getattr(_api(), f'{verb}_project_proposed_wells')
    method(PROJECT_ID, _records(1)[0])
    assert recorder.calls[0].body == _records(1)
    with pytest.raises(ValueError, match='at least one proposed well'):
        method(PROJECT_ID, [])
    assert len(recorder.calls) == 1


def test_by_id_reads_and_writes(monkeypatch: MonkeyPatch) -> None:
    well: Item = {'chosenID': 'SAMPLE-1', 'planId': PLAN_ID}
    recorder = install_recording_transport(
        monkeypatch, FakeResponse(200, well), FakeResponse(200, RESULT), FakeResponse(200, RESULT)
    )
    api = _api()
    assert api.get_project_proposed_well_by_id(PROJECT_ID, WELL_ID) == well
    assert api.put_project_proposed_well_by_id(PROJECT_ID, WELL_ID, well) == RESULT
    assert api.patch_project_proposed_well_by_id(PROJECT_ID, WELL_ID, {'county': 'X'}) == RESULT
    assert [(call.method, call.url, call.body) for call in recorder.calls] == [
        ('GET', BY_ID_URL, None),
        ('PUT', BY_ID_URL, well),
        ('PATCH', BY_ID_URL, {'county': 'X'}),
    ]


def test_delete_by_id_sends_delete_and_refuses_a_blank_id(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(204, headers={'X-Delete-Count': '1'}))
    headers = _api().delete_project_proposed_well_by_id(PROJECT_ID, WELL_ID)
    assert recorder.methods_and_urls == [('DELETE', BY_ID_URL)]
    assert headers['X-Delete-Count'] == '1'
    for blank in ('', ' '):
        with pytest.raises(ValueError, match='blank'):
            _api().delete_project_proposed_well_by_id(PROJECT_ID, blank)
    assert len(recorder.calls) == 1


@pytest.mark.parametrize(
    ('arguments', 'query'),
    [
        ({'proposed_well_id': WELL_ID}, f'id={WELL_ID}'),
        ({'chosen_id': 'SAMPLE-1', 'data_source': 'other'}, 'chosenID=SAMPLE-1&dataSource=other'),
    ],
)
def test_delete_by_selector_sends_it(monkeypatch: MonkeyPatch, arguments: dict[str, str], query: str) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(204, headers={'X-Delete-Count': '1'}))
    _api().delete_project_proposed_wells(PROJECT_ID, **arguments)
    [call] = recorder.calls
    assert call.method == 'DELETE'
    assert sorted(call.url.split('?', 1)[1].split('&')) == sorted(query.split('&'))
    assert call.url.startswith(COLLECTION_URL + '?')


@pytest.mark.parametrize(
    'arguments',
    [
        {},
        {'proposed_well_id': ''},
        {'proposed_well_id': '  '},
        {'chosen_id': 'SAMPLE-1'},
        {'data_source': 'other'},
        {'chosen_id': '', 'data_source': 'other'},
        {'chosen_id': 'SAMPLE-1', 'data_source': ''},
        {'proposed_well_id': '', 'chosen_id': 'SAMPLE-1', 'data_source': 'other'},
        {'proposed_well_id': WELL_ID, 'chosen_id': ''},
        {'proposed_well_id': WELL_ID, 'chosen_id': 'SAMPLE-1'},
        {'proposed_well_id': WELL_ID, 'chosen_id': 'SAMPLE-1', 'data_source': 'other'},
    ],
)
def test_delete_by_selector_refuses_a_selector_that_could_widen(monkeypatch: MonkeyPatch, arguments: Any) -> None:
    recorder = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().delete_project_proposed_wells(PROJECT_ID, **arguments)
    assert recorder.calls == []


def test_delete_by_selector_is_keyword_only() -> None:
    api: Any = _api()
    with pytest.raises(TypeError):
        api.delete_project_proposed_wells(PROJECT_ID, 'SAMPLE-1')
