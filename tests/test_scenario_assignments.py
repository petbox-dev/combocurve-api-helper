from typing import Any

import pytest

from tests.http_fakes import V1, FakeResponse, install_recording_transport, make_offline_api

SCENARIO = f'{V1}/projects/p/scenarios/sc'


def test_scenario_assignments_url_and_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    api = make_offline_api()
    assert api.get_scenario_econ_model_assignments_url('p', 'sc') == f'{SCENARIO}/assignments/econ-models'
    transport = install_recording_transport(monkeypatch, FakeResponse(200, [{'grid': 'row'}]))
    result: object = api.get_scenario_econ_model_assignments('p', 'sc')
    assert result == [{'grid': 'row'}]
    assert [(call.method, call.url, call.params) for call in transport.calls] == [
        ('GET', f'{SCENARIO}/assignments/econ-models', {'take': 500})
    ]


def test_scenario_econ_model_assignments_split_well_ids_by_100(monkeypatch: pytest.MonkeyPatch) -> None:
    well_ids = [f'{index:024x}' for index in range(101)]
    transport = install_recording_transport(monkeypatch, FakeResponse(200, [{'w': 1}]), FakeResponse(200, [{'w': 2}]))

    result: object = make_offline_api().get_scenario_econ_model_assignments(
        'p', 'sc', {'wellId': well_ids, 'model': 'dates'}
    )

    assert result == [{'w': 1}, {'w': 2}]
    assert [call.url.count('wellId=') for call in transport.calls] == [100, 1]
    assert all('model=dates' in call.url for call in transport.calls)


def test_delete_scenario_qualifiers_sends_each_name_as_a_repeated_key(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(204, None, headers={'X-Delete-Count': '2'}))

    make_offline_api().delete_scenario_qualifiers('p', 'sc', ['dates'], ['Seller', 'Buyer'])

    assert transport.calls[0].url.endswith('?econNames=dates&qualifierNames=Seller&qualifierNames=Buyer')


@pytest.mark.parametrize(
    ('econ_names', 'qualifier_names'),
    [('dates', [f'Q{index}' for index in range(21)]), ([f'e{index}' for index in range(21)], 'P50'), ('dates', 'A,')],
)
def test_delete_scenario_qualifiers_refuses_too_many_or_blank_names(
    monkeypatch: pytest.MonkeyPatch, econ_names: Any, qualifier_names: Any
) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError):
        make_offline_api().delete_scenario_qualifiers('p', 'sc', econ_names, qualifier_names)

    assert transport.calls == []


def test_delete_scenario_qualifiers_uses_plural_econ_names(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, [], headers={'X-Delete-Count': '1'}))

    headers: Any = make_offline_api().delete_scenario_qualifiers('p', 'sc', 'dates', 'P50')

    assert headers == {'X-Delete-Count': '1'}
    (call,) = transport.calls
    assert (call.method, call.body) == ('DELETE', None)
    assert 'econNames=dates' in call.url
    assert 'qualifierNames=P50' in call.url
    assert 'econName=' not in call.url.replace('econNames=', '')


def test_well_incrementals_url_and_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    api = make_offline_api()
    incrementals = f'{SCENARIO}/well-assignments/incrementals'
    assert api.get_scenario_well_incrementals_url('p', 'sc') == incrementals
    filtered_url = api.get_scenario_well_incrementals_url('p', 'sc', {'wellId': 'w1'})
    assert filtered_url.startswith(f'{incrementals}?')
    assert 'wellId=w1' in filtered_url
    transport = install_recording_transport(monkeypatch, FakeResponse(200, [{'inc': 1}]))
    result: object = api.get_scenario_well_incrementals('p', 'sc')
    assert result == [{'inc': 1}]
    assert [(call.method, call.url, call.params) for call in transport.calls] == [('GET', incrementals, {'take': 500})]


def test_econ_model_assignment_put_and_delete_send_one_request_and_refuse_over_500(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = make_offline_api()
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(207, [{'status': 'ok'}]),
        FakeResponse(200, [], headers={'X-Delete-Count': '1'}),
        FakeResponse(207, [{'status': 'ok'}]),
    )

    records: Any = [{'model': 'pricing'}]
    put_result: Any = api.put_scenario_econ_model_assignments('p', 'sc', records)
    assert put_result == [{'status': 'ok'}]
    headers: Any = api.delete_scenario_econ_model_assignments('p', 'sc', [{'model': 'risking', 'wellIds': ['w1']}])
    assert headers == {'X-Delete-Count': '1'}
    # These writes are all-or-nothing: 500 records (the limit) still go as ONE request, not split.
    at_limit: Any = [{'model': 'pricing'}] * 500
    api.put_scenario_econ_model_assignments('p', 'sc', at_limit)
    assert [(call.method, call.url, call.body) for call in transport.calls] == [
        ('PUT', f'{SCENARIO}/assignments/econ-models', records),
        ('DELETE', f'{SCENARIO}/assignments/econ-models', [{'model': 'risking', 'wellIds': ['w1']}]),
        ('PUT', f'{SCENARIO}/assignments/econ-models', at_limit),
    ]

    over_limit: Any = [{'model': 'pricing'}] * 501
    with pytest.raises(ValueError):
        api.put_scenario_econ_model_assignments('p', 'sc', over_limit)
    with pytest.raises(ValueError):
        api.delete_scenario_econ_model_assignments('p', 'sc', [{'model': 'risking', 'wellIds': ['w1']}] * 501)
    with pytest.raises(ValueError):
        api.put_scenario_econ_model_assignments('p', 'sc', [])
    assert len(transport.calls) == 3
