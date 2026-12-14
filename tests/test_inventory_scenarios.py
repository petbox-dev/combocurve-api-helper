"""Inventory scenarios: verb, url, query, body and result of each method. No live API.

The route paths and docs slugs are also checked against the Postman collection by `test_route_paths.py`
and `test_docstring_slugs.py`.
"""

from typing import Any

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper.base import ItemList
from combocurve_api_helper.inventory_scenarios import (
    GET_LIMIT,
    GET_LIMIT_ASSIGNMENTS,
    InventoryScenarios,
)
from tests.http_fakes import V1, FakeResponse, StubAuth, install_recording_transport, object_ids

PROJECT_ID = '000000000000000000000001'
SCENARIO_ID = '000000000000000000000002'
TABLE_ID = '000000000000000000000003'
WELL_ID = '000000000000000000000004'
BASE_URL = f'{V1}/projects/{PROJECT_ID}/inventory/scenarios'
SCENARIO_URL = f'{BASE_URL}/{SCENARIO_ID}'
ENVELOPE = {'generalErrors': [], 'results': [], 'failedCount': 0, 'successCount': 1}


def _api() -> InventoryScenarios:
    return InventoryScenarios(auth=StubAuth())


def test_urls() -> None:
    api = _api()
    assert api.get_inventory_scenarios_url(PROJECT_ID) == BASE_URL
    assert api.get_inventory_scenarios_url(PROJECT_ID, {'name': 'A B'}) == f'{BASE_URL}?name=A%20B'
    assert api.get_inventory_scenario_by_id_url(PROJECT_ID, SCENARIO_ID) == SCENARIO_URL
    assert api.get_inventory_scenario_plans_url(PROJECT_ID, SCENARIO_ID) == f'{SCENARIO_URL}/plans'
    assert api.get_inventory_scenario_econ_model_assignments_url(PROJECT_ID, SCENARIO_ID, {'wellId': ['a', 'b']}) == (
        f'{SCENARIO_URL}/assignments/econ-models?wellId=a&wellId=b'
    )
    assert api.get_inventory_scenario_model_assignments_url(PROJECT_ID, SCENARIO_ID) == (
        f'{SCENARIO_URL}/assignments/models'
    )
    assert api.get_inventory_scenario_lookup_table_assignments_url(PROJECT_ID, SCENARIO_ID, {'column': 'pricing'}) == (
        f'{SCENARIO_URL}/assignments/lookup-tables?column=pricing'
    )
    assert api.get_inventory_scenario_lookup_table_assignment_by_id_url(PROJECT_ID, SCENARIO_ID, TABLE_ID) == (
        f'{SCENARIO_URL}/assignments/lookup-tables/{TABLE_ID}'
    )
    assert api.get_inventory_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID) == f'{SCENARIO_URL}/qualifiers'
    assert api.get_inventory_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID, 'OwnershipReversion') == (
        f'{SCENARIO_URL}/qualifiers?econName=ownershipReversion'
    )


@pytest.mark.parametrize(
    ('econ_name', 'sent'),
    [
        ('FluidModel', 'fluidModel'),
        ('fluidModel', 'fluidModel'),
        ('fluid-models', 'fluidModel'),
        ('GeneralOptions', 'generalOptions'),
        ('general-options', 'generalOptions'),
        ('ownership-reversions', 'ownershipReversion'),
        ('Forecast', 'forecast'),
    ],
)
def test_the_inventory_qualifier_url_sends_any_known_type_in_its_camel_case_form(econ_name: str, sent: str) -> None:
    # This route was never probed, so the scenario route's `hasQualifiers` list is not applied to it.
    url = _api().get_inventory_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID, econ_name)
    assert url == f'{SCENARIO_URL}/qualifiers?econName={sent}'


def test_the_inventory_qualifier_url_refuses_an_unknown_name() -> None:
    with pytest.raises(ValueError, match='not an econ model name'):
        _api().get_inventory_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID, 'NotAType')


def test_list_follows_every_page_in_api_order(monkeypatch: MonkeyPatch) -> None:
    next_link = f'<{BASE_URL}?cursor=abc&take=25>; rel="next"'
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'id': 'b'}], headers={'Link': next_link}),
        FakeResponse(200, [{'id': 'a'}]),
    )
    assert _api().get_inventory_scenarios(PROJECT_ID, {'name': 'X'}) == [{'id': 'b'}, {'id': 'a'}]
    assert transport.calls[0].method == 'GET'
    assert transport.calls[0].url == f'{BASE_URL}?name=X'
    assert transport.calls[0].params == {'take': GET_LIMIT}
    assert transport.calls[1].url == f'{BASE_URL}?cursor=abc&take=25'


def test_count_reads_the_header(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, headers={'X-Query-Count': '7'}))
    assert _api().count_inventory_scenarios(PROJECT_ID) == 7
    assert transport.methods_and_urls == [('HEAD', BASE_URL)]


def test_get_by_id_and_delete(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, {'id': SCENARIO_ID, 'name': 'Sample Scenario A', 'planIds': []}),
        FakeResponse(204, headers={'X-Delete-Count': '1'}),
    )
    api = _api()
    assert api.get_inventory_scenario_by_id(PROJECT_ID, SCENARIO_ID)['name'] == 'Sample Scenario A'
    assert api.delete_inventory_scenario_by_id(PROJECT_ID, SCENARIO_ID)['X-Delete-Count'] == '1'
    assert transport.methods_and_urls == [('GET', SCENARIO_URL), ('DELETE', SCENARIO_URL)]


def test_delete_refuses_a_blank_scenario_id(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().delete_inventory_scenario_by_id(PROJECT_ID, '')
    assert transport.calls == []


def test_post_scenarios_splits_into_requests_of_ten(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE), FakeResponse(207, ENVELOPE))
    data: ItemList = [{'name': f'Sample Scenario {index}', 'planIds': ['p']} for index in range(11)]
    assert len(_api().post_inventory_scenarios(PROJECT_ID, data)) == 2
    assert [len(call.body) for call in transport.calls] == [10, 1]
    assert {call.url for call in transport.calls} == {BASE_URL}


def test_post_scenarios_refuses_empty_data(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().post_inventory_scenarios(PROJECT_ID, [])
    assert transport.calls == []


def test_add_plans_sends_one_object(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'status': 'ok', 'code': 200, 'id': 'x'}))
    assert _api().post_inventory_scenario_plans(PROJECT_ID, SCENARIO_ID, ['p1', 'p2'])['code'] == 200
    assert transport.calls[0].method == 'POST'
    assert transport.calls[0].url == f'{SCENARIO_URL}/plans'
    assert transport.calls[0].body == {'planIds': ['p1', 'p2']}


@pytest.mark.parametrize('plan_ids', [[], [''], object_ids(501), 'abc'])
def test_add_plans_refusals(monkeypatch: MonkeyPatch, plan_ids: Any) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().post_inventory_scenario_plans(PROJECT_ID, SCENARIO_ID, plan_ids)
    assert transport.calls == []


def test_econ_model_grid_batches_wells_by_100(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, [{'wellId': 'a'}]), FakeResponse(200, []))
    rows = _api().get_inventory_scenario_econ_model_assignments(
        PROJECT_ID, SCENARIO_ID, {'wellId': object_ids(101), 'model': 'fluidModel'}
    )
    assert rows == [{'wellId': 'a'}]
    assert len(transport.calls) == 2
    assert transport.calls[0].url.count('wellId=') == 100
    assert transport.calls[1].url.count('wellId=') == 1
    assert 'model=fluidModel' in transport.calls[0].url
    assert transport.calls[0].params == {'take': GET_LIMIT_ASSIGNMENTS}


def test_model_grid_read_url(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))
    _api().get_inventory_scenario_model_assignments(PROJECT_ID, SCENARIO_ID)
    assert transport.calls[0].url == f'{SCENARIO_URL}/assignments/models'


def test_econ_model_put_and_delete(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE), FakeResponse(204))
    records: ItemList = [{'econModelId': 'm', 'model': 'fluidModel', 'qualifierName': 'Q', 'wellIds': [WELL_ID]}]
    api = _api()
    assert api.put_inventory_scenario_econ_model_assignments(PROJECT_ID, SCENARIO_ID, records) == [ENVELOPE]
    api.delete_inventory_scenario_econ_model_assignments(
        PROJECT_ID, SCENARIO_ID, [{'model': 'fluidModel', 'allWells': True}]
    )
    assert transport.methods_and_urls == [
        ('PUT', f'{SCENARIO_URL}/assignments/econ-models'),
        ('DELETE', f'{SCENARIO_URL}/assignments/econ-models'),
    ]
    assert transport.calls[0].body == records


def test_model_put_adds_wells_to_forecast_only_on_request(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE), FakeResponse(207, ENVELOPE))
    records: ItemList = [{'model': 'forecast', 'modelId': 'f', 'wellIds': [WELL_ID]}]
    api = _api()
    api.put_inventory_scenario_model_assignments(PROJECT_ID, SCENARIO_ID, records)
    api.put_inventory_scenario_model_assignments(PROJECT_ID, SCENARIO_ID, records, add_wells_to_forecast=True)
    assert transport.calls[0].url == f'{SCENARIO_URL}/assignments/models'
    assert transport.calls[1].url == f'{SCENARIO_URL}/assignments/models?addWellsToForecast=true'


def test_model_delete(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(204))
    _api().delete_inventory_scenario_model_assignments(
        PROJECT_ID, SCENARIO_ID, [{'model': 'forecast', 'allWells': True}]
    )
    assert transport.methods_and_urls == [('DELETE', f'{SCENARIO_URL}/assignments/models')]


@pytest.mark.parametrize(
    'method',
    [
        'put_inventory_scenario_econ_model_assignments',
        'put_inventory_scenario_model_assignments',
        'delete_inventory_scenario_econ_model_assignments',
        'delete_inventory_scenario_model_assignments',
    ],
)
@pytest.mark.parametrize('data', [[], [{'model': 'm', 'allWells': True}] * 501])
def test_assignment_writes_refuse_empty_and_too_long(monkeypatch: MonkeyPatch, method: str, data: ItemList) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        getattr(_api(), method)(PROJECT_ID, SCENARIO_ID, data)
    assert transport.calls == []


@pytest.mark.parametrize(
    'method',
    ['delete_inventory_scenario_econ_model_assignments', 'delete_inventory_scenario_model_assignments'],
)
@pytest.mark.parametrize('data', [[{'model': 'm', 'wellIds': []}], [{'model': 'm'}], [{'model': 'm', 'wellIds': ['']}]])
def test_assignment_deletes_refuse_a_record_that_names_no_well(
    monkeypatch: MonkeyPatch, method: str, data: ItemList
) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        getattr(_api(), method)(PROJECT_ID, SCENARIO_ID, data)
    assert transport.calls == []


def test_assignment_put_refuses_more_than_25000_well_ids(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)
    data: ItemList = [{'model': 'm', 'wellIds': object_ids(500)} for _ in range(51)]
    with pytest.raises(ValueError):
        _api().put_inventory_scenario_econ_model_assignments(PROJECT_ID, SCENARIO_ID, data)
    assert transport.calls == []


def test_lookup_table_read_write(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch, FakeResponse(200, [{'column': 'pricing'}]), FakeResponse(207, ENVELOPE), FakeResponse(200, [])
    )
    api = _api()
    api.get_inventory_scenario_lookup_table_assignments(PROJECT_ID, SCENARIO_ID, {'column': 'pricing'})
    records: ItemList = [{'column': 'pricing', 'lookUpTableId': TABLE_ID, 'wellIds': [WELL_ID]}]
    api.put_inventory_scenario_lookup_table_assignments(PROJECT_ID, SCENARIO_ID, records)
    api.get_inventory_scenario_lookup_table_assignment_by_id(PROJECT_ID, SCENARIO_ID, TABLE_ID)
    assert transport.methods_and_urls == [
        ('GET', f'{SCENARIO_URL}/assignments/lookup-tables?column=pricing'),
        ('PUT', f'{SCENARIO_URL}/assignments/lookup-tables'),
        ('GET', f'{SCENARIO_URL}/assignments/lookup-tables/{TABLE_ID}'),
    ]


def test_lookup_table_put_refuses_empty_and_too_long(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)
    api = _api()
    with pytest.raises(ValueError):
        api.put_inventory_scenario_lookup_table_assignments(PROJECT_ID, SCENARIO_ID, [])
    with pytest.raises(ValueError):
        api.put_inventory_scenario_lookup_table_assignments(PROJECT_ID, SCENARIO_ID, [{'column': 'a'}] * 501)
    assert transport.calls == []


def test_lookup_table_unassign_returns_the_207_results(monkeypatch: MonkeyPatch) -> None:
    body = {'generalErrors': [], 'results': [{'status': 'OK', 'code': 200, 'id': WELL_ID}], 'successCount': 1}
    transport = install_recording_transport(monkeypatch, FakeResponse(207, body))
    result = _api().delete_inventory_scenario_lookup_table_assignment_by_id(
        PROJECT_ID, SCENARIO_ID, TABLE_ID, [WELL_ID], qualifier_name='Seller', incremental_index=1
    )
    assert result == body
    assert transport.calls[0].method == 'DELETE'
    assert transport.calls[0].url == (
        f'{SCENARIO_URL}/assignments/lookup-tables/{TABLE_ID}?incrementalIndex=1&qualifierName=Seller'
    )
    assert transport.calls[0].body == [WELL_ID]


def test_lookup_table_unassign_without_options_has_no_query(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE))
    _api().delete_inventory_scenario_lookup_table_assignment_by_id(PROJECT_ID, SCENARIO_ID, TABLE_ID, [WELL_ID])
    assert transport.calls[0].url == f'{SCENARIO_URL}/assignments/lookup-tables/{TABLE_ID}'


@pytest.mark.parametrize(
    ('table_id', 'well_ids'), [(TABLE_ID, []), (TABLE_ID, ['']), (TABLE_ID, object_ids(501)), ('', [WELL_ID])]
)
def test_lookup_table_unassign_refusals(monkeypatch: MonkeyPatch, table_id: str, well_ids: list[str]) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().delete_inventory_scenario_lookup_table_assignment_by_id(PROJECT_ID, SCENARIO_ID, table_id, well_ids)
    assert transport.calls == []


def test_qualifiers(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, {'capex': ['Default']}),
        FakeResponse(207, ENVELOPE),
        FakeResponse(207, ENVELOPE),
        FakeResponse(204),
    )
    api = _api()
    assert api.get_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, 'Capex') == {'capex': ['Default']}
    api.post_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, [{'econModel': 'fluidModel', 'name': 'Q'}])
    api.put_inventory_scenario_qualifiers(
        PROJECT_ID, SCENARIO_ID, [{'econModel': 'fluidModel', 'name': 'Q', 'newName': 'R'}]
    )
    api.delete_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, 'fluidModel', 'R')
    assert transport.methods_and_urls == [
        ('GET', f'{SCENARIO_URL}/qualifiers?econName=capex'),
        ('POST', f'{SCENARIO_URL}/qualifiers'),
        ('PUT', f'{SCENARIO_URL}/qualifiers'),
        ('DELETE', f'{SCENARIO_URL}/qualifiers?econNames=fluidModel&qualifierNames=R'),
    ]


def test_qualifier_delete_allows_20_names_and_refuses_21(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(204))
    api = _api()
    api.delete_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, 'capex', ','.join(f'q{i}' for i in range(20)))
    assert len(transport.calls) == 1
    with pytest.raises(ValueError):
        api.delete_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, 'capex', ','.join(f'q{i}' for i in range(21)))
    assert len(transport.calls) == 1


@pytest.mark.parametrize(('econ_names', 'qualifier_names'), [('', 'Q'), ('capex', ''), ('', '')])
def test_qualifier_delete_refuses_a_blank_filter(
    monkeypatch: MonkeyPatch, econ_names: str, qualifier_names: str
) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().delete_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, econ_names, qualifier_names)
    assert transport.calls == []


def test_qualifier_writes_refuse_empty_data(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError):
        _api().post_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, [])
    with pytest.raises(ValueError):
        _api().put_inventory_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, [])
    assert transport.calls == []
