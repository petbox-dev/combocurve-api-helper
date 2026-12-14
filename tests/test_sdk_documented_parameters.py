"""Parameters and page sizes that ComboCurve's C# SDK documents and the helper now passes
(`docs/todo/open/sdk-documented-parameters-the-helper-cannot-pass.md`). Offline: each test reads what the
recording transport was sent."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.http_fakes import V1, V2, FakeResponse, install_recording_transport, make_offline_api

if TYPE_CHECKING:
    from pytest import MonkeyPatch

    from combocurve_api_helper.base import Item

PROJECT_ID = 'aaaaaaaaaaaaaaaaaaaaaaaa'
SCENARIO_ID = 'bbbbbbbbbbbbbbbbbbbbbbbb'
RUN_ID = 'cccccccccccccccccccccccc'
MODEL_ID = 'dddddddddddddddddddddddd'
FORECAST_ID = 'eeeeeeeeeeeeeeeeeeeeeeee'
WELL_ID = '111111111111111111111111'

DELETED = FakeResponse(204, headers={'X-Delete-Count': '1'})


def query_of(url: str) -> dict[str, list[str]]:
    """The query string of `url` as `parse_qs` reads it (each key to the list of its values)."""
    return parse_qs(urlsplit(url).query, keep_blank_values=True)


def path_of(url: str) -> str:
    """`url` without its query string."""
    return url.split('?', 1)[0]


# ---------------------------------------------------------------------------------------------------------------
# 1. incrementalIndex on the econ-model assignment DELETE
# ---------------------------------------------------------------------------------------------------------------


def test_the_assignment_delete_sends_incremental_index(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_econ_model_assignments_by_type_by_id(
        PROJECT_ID, 'FluidModel', MODEL_ID, SCENARIO_ID, qualifier_name='Q', wells=[WELL_ID], incremental_index=2
    )

    (call,) = transport.calls
    assert path_of(call.url) == f'{V1}/projects/{PROJECT_ID}/econ-models/fluid-models/{MODEL_ID}/assignments'
    assert query_of(call.url) == {
        'scenarioId': [SCENARIO_ID],
        'qualifierName': ['Q'],
        'wells': [WELL_ID],
        'incrementalIndex': ['2'],
    }


def test_the_generated_assignment_delete_passes_incremental_index(monkeypatch: MonkeyPatch) -> None:
    # FluidModel is the canary for the kebab route (CLAUDE.md).
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_fluid_assignments_by_id(
        PROJECT_ID, MODEL_ID, SCENARIO_ID, qualifier_name='Q', all_wells=True, incremental_index=0
    )

    (call,) = transport.calls
    assert '/econ-models/fluid-models/' in call.url
    assert query_of(call.url)['incrementalIndex'] == ['0']
    assert query_of(call.url)['allWells'] == ['true']


def test_no_incremental_index_sends_none(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_capex_assignments_by_id(PROJECT_ID, MODEL_ID, SCENARIO_ID, 'Q', wells=[WELL_ID])

    assert 'incrementalIndex' not in query_of(transport.calls[0].url)


@pytest.mark.parametrize('incremental_index', [-1, True, 1.5, '1'])
def test_an_incremental_index_that_is_not_a_whole_number_of_0_or_more_is_refused(
    monkeypatch: MonkeyPatch, incremental_index: Any
) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='incremental_index'):
        make_offline_api().delete_econ_model_assignments_by_type_by_id(
            PROJECT_ID, 'Capex', MODEL_ID, SCENARIO_ID, 'Q', wells=[WELL_ID], incremental_index=incremental_index
        )
    assert transport.calls == []


@pytest.mark.parametrize('incremental_index', [-1, True, False, 1.5, '1'])
@pytest.mark.parametrize(
    'method_name',
    ['delete_scenario_lookup_table_assignment_by_id', 'delete_inventory_scenario_lookup_table_assignment_by_id'],
)
def test_a_lookup_table_unassign_refuses_an_incremental_index_that_is_not_a_whole_number(
    monkeypatch: MonkeyPatch, method_name: str, incremental_index: Any
) -> None:
    # The same check as the econ-model unassign: `True` went out as `incrementalIndex=True`.
    transport = install_recording_transport(monkeypatch, DELETED)

    with pytest.raises(ValueError, match='incremental_index'):
        getattr(make_offline_api(), method_name)(
            PROJECT_ID, SCENARIO_ID, MODEL_ID, [WELL_ID], incremental_index=incremental_index
        )
    assert transport.calls == []


def test_a_lookup_table_unassign_sends_a_whole_incremental_index() -> None:
    from combocurve_api_helper._assignment_requests import _lookup_table_unassign_filters

    assert _lookup_table_unassign_filters(0, None) == {'incrementalIndex': '0'}
    assert _lookup_table_unassign_filters(3, 'Q') == {'incrementalIndex': '3', 'qualifierName': 'Q'}


# ---------------------------------------------------------------------------------------------------------------
# 2. Monthly export POST filters and GET page size
# ---------------------------------------------------------------------------------------------------------------


def test_the_monthly_export_post_sends_combo_name_date_and_well_as_query(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'id': 'export-1'}))

    export_id = make_offline_api().post_econ_run_monthly_export(
        PROJECT_ID, SCENARIO_ID, RUN_ID, combo_name='Combo A', date='2030-01-01', well=f' {WELL_ID} '
    )

    assert export_id == 'export-1'
    (call,) = transport.calls
    assert call.method == 'POST'
    assert call.body is None
    assert query_of(call.url) == {'comboName': ['Combo A'], 'date': ['2030-01-01'], 'well': [WELL_ID]}
    assert '%20' in call.url  # a space in the combo name is encoded, not `+`


def test_the_monthly_export_post_without_filters_sends_no_query(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'id': 'export-1'}))

    make_offline_api().post_econ_run_monthly_export(PROJECT_ID, SCENARIO_ID, RUN_ID)

    assert '?' not in transport.calls[0].url


@pytest.mark.parametrize('keyword', ['combo_name', 'date', 'well'])
def test_a_blank_monthly_export_filter_is_refused(monkeypatch: MonkeyPatch, keyword: str) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match=keyword):
        make_offline_api().post_econ_run_monthly_export(PROJECT_ID, SCENARIO_ID, RUN_ID, **{keyword: ' '})
    assert transport.calls == []


def test_the_monthly_export_read_asks_for_pages_of_2000(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'id': 'x', 'results': []}))

    make_offline_api().get_econ_run_monthly_export(PROJECT_ID, SCENARIO_ID, RUN_ID, 'export-1')

    assert transport.calls[0].params['take'] == 2000
    assert transport.calls[0].params['concurrency'] == 10


@pytest.mark.parametrize('body', [{}, {'status': 'created'}, [], {'id': None}])
def test_a_monthly_export_post_answered_with_no_id_raises_a_clear_error(monkeypatch: MonkeyPatch, body: Any) -> None:
    # The export may have been created; a bare `KeyError: 'id'` said neither that nor what was missing.
    install_recording_transport(monkeypatch, FakeResponse(200, body))

    with pytest.raises(RuntimeError, match='no id') as caught:
        make_offline_api().post_econ_run_monthly_export(PROJECT_ID, SCENARIO_ID, RUN_ID)
    assert 'may have been created' in str(caught.value)
    assert not isinstance(caught.value, KeyError)


# ---------------------------------------------------------------------------------------------------------------
# 3. Monthly econ results: comboName, startDate, endDate; page size
# ---------------------------------------------------------------------------------------------------------------


def test_monthly_econ_results_send_combo_name_and_dates(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'combos': []}))

    make_offline_api().get_econ_run_monthly_econ_result_by_id(
        PROJECT_ID,
        SCENARIO_ID,
        RUN_ID,
        ['net_income', 'gross_oil_well_head_volume'],
        combo_name='Combo A',
        start_date='2030-01-01',
        end_date='2031-12-01',
    )

    (call,) = transport.calls
    assert query_of(call.url) == {
        'columns': ['net_income,gross_oil_well_head_volume'],
        'comboName': ['Combo A'],
        'startDate': ['2030-01-01'],
        'endDate': ['2031-12-01'],
    }
    assert call.params['take'] == 1000


def test_monthly_econ_results_without_the_new_filters_send_columns_only(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'combos': []}))

    make_offline_api().get_econ_run_monthly_econ_result_by_id(PROJECT_ID, SCENARIO_ID, RUN_ID, ['net_income'])

    assert query_of(transport.calls[0].url) == {'columns': ['net_income']}


@pytest.mark.parametrize('keyword', ['combo_name', 'start_date', 'end_date'])
def test_a_blank_monthly_econ_result_filter_is_refused(monkeypatch: MonkeyPatch, keyword: str) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match=keyword):
        make_offline_api().get_econ_run_monthly_econ_result_by_id(
            PROJECT_ID, SCENARIO_ID, RUN_ID, ['net_income'], **{keyword: ''}
        )
    assert transport.calls == []


# ---------------------------------------------------------------------------------------------------------------
# 4. delete_scenarios takes lists of names and ids
# ---------------------------------------------------------------------------------------------------------------


def test_delete_scenarios_sends_each_name_and_id_as_a_repeated_key(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_scenarios(
        PROJECT_ID, scenario_name=[' Base ', 'Upside'], scenario_id=[f' {SCENARIO_ID} ', RUN_ID]
    )

    (call,) = transport.calls
    assert call.method == 'DELETE'
    assert path_of(call.url) == f'{V1}/projects/{PROJECT_ID}/scenarios'
    # Names go as given; ids are stripped.
    assert query_of(call.url) == {'name': [' Base ', 'Upside'], 'id': [SCENARIO_ID, RUN_ID]}


def test_delete_scenarios_still_takes_one_name(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_scenarios(PROJECT_ID, scenario_name='Base, with a comma')

    assert query_of(transport.calls[0].url) == {'name': ['Base, with a comma']}


@pytest.mark.parametrize('keyword', ['scenario_name', 'scenario_id'])
def test_delete_scenarios_refuses_more_than_100_values(monkeypatch: MonkeyPatch, keyword: str) -> None:
    transport = install_recording_transport(monkeypatch)
    values = [f'{index:024x}' for index in range(101)]

    with pytest.raises(ValueError, match='at most 100'):
        make_offline_api().delete_scenarios(PROJECT_ID, **{keyword: values})
    assert transport.calls == []


def test_delete_scenarios_takes_100_values(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_scenarios(PROJECT_ID, scenario_id=[f'{index:024x}' for index in range(100)])

    assert len(query_of(transport.calls[0].url)['id']) == 100


class _ArrayLike:
    """Iterable and sized, like a numpy array, but not a `Sequence`."""

    def __init__(self, *values: str) -> None:
        self.values = values

    def __iter__(self) -> Any:
        return iter(self.values)

    def __len__(self) -> int:
        return len(self.values)


@pytest.mark.parametrize('keyword', ['scenario_name', 'scenario_id'])
@pytest.mark.parametrize(
    'make_values',
    [
        lambda: {SCENARIO_ID},
        lambda: frozenset({SCENARIO_ID}),
        lambda: (value for value in [SCENARIO_ID]),
        lambda: {SCENARIO_ID: 1}.keys(),
        lambda: _ArrayLike(SCENARIO_ID),
    ],
    ids=['set', 'frozenset', 'generator', 'dict_keys', 'array_like'],
)
def test_delete_scenarios_refuses_an_iterable_that_is_neither_a_str_nor_a_sequence(
    monkeypatch: MonkeyPatch, keyword: str, make_values: Any
) -> None:
    # A set has no order and a generator is read once; neither is a list of values to send.
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match=rf'{keyword}.*str or a sequence'):
        make_offline_api().delete_scenarios(PROJECT_ID, **{keyword: make_values()})
    assert transport.calls == []


def test_delete_scenarios_refuses_a_numpy_array(monkeypatch: MonkeyPatch) -> None:
    numpy = pytest.importorskip('numpy')
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match=r'scenario_id.*str or a sequence'):
        make_offline_api().delete_scenarios(PROJECT_ID, scenario_id=numpy.array([SCENARIO_ID]))
    assert transport.calls == []


@pytest.mark.parametrize(
    ('keyword', 'values'),
    [('scenario_name', []), ('scenario_name', ['Base', ' ']), ('scenario_id', []), ('scenario_id', [WELL_ID, ''])],
)
def test_delete_scenarios_refuses_an_empty_list_or_a_blank_element(
    monkeypatch: MonkeyPatch, keyword: str, values: list[str]
) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match=keyword):
        make_offline_api().delete_scenarios(PROJECT_ID, **{keyword: values})
    assert transport.calls == []


# ---------------------------------------------------------------------------------------------------------------
# 5. expirationHours on the v2 export status reads
# ---------------------------------------------------------------------------------------------------------------

EXPORT_READS = [
    ('get_export_forecast_parameters_by_job_id', 'forecast-parameters'),
    ('get_export_forecast_volumes_by_job_id', 'forecast-volumes'),
    ('get_export_econ_monthly_by_job_id', 'econ-monthly'),
    ('get_export_econ_one_liners_by_job_id', 'econ-one-liners'),
]


@pytest.mark.parametrize(('method_name', 'kind'), EXPORT_READS)
def test_an_export_read_sends_expiration_hours(monkeypatch: MonkeyPatch, method_name: str, kind: str) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'status': 'failed'}))

    getattr(make_offline_api(), method_name)('job-1', expiration_hours=3)

    assert transport.calls[0].url == f'{V2}/exports/{kind}/job-1?expirationHours=3'


@pytest.mark.parametrize(('method_name', 'kind'), EXPORT_READS)
def test_an_export_read_without_expiration_hours_sends_no_query(
    monkeypatch: MonkeyPatch, method_name: str, kind: str
) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'status': 'failed'}))

    getattr(make_offline_api(), method_name)('job-1')

    assert transport.calls[0].url == f'{V2}/exports/{kind}/job-1'


@pytest.mark.parametrize('method_name', [name for name, _kind in EXPORT_READS])
@pytest.mark.parametrize('hours', [0, 25, True, 1.5, '3'])
def test_an_expiration_outside_1_to_24_whole_hours_is_refused(
    monkeypatch: MonkeyPatch, method_name: str, hours: Any
) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='expiration_hours'):
        getattr(make_offline_api(), method_name)('job-1', expiration_hours=hours)
    assert transport.calls == []


@pytest.mark.parametrize('hours', [1, 24])
def test_the_ends_of_the_expiration_range_are_sent(monkeypatch: MonkeyPatch, hours: int) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'status': 'failed'}))

    make_offline_api().get_export_econ_monthly_by_job_id('job-1', expiration_hours=hours)

    assert query_of(transport.calls[0].url) == {'expirationHours': [str(hours)]}


EXPORT_WAITS = [
    ('wait_for_export_forecast_parameters', 'forecast-parameters'),
    ('wait_for_export_forecast_volumes', 'forecast-volumes'),
    ('wait_for_export_econ_monthly', 'econ-monthly'),
    ('wait_for_export_econ_one_liners', 'econ-one-liners'),
]


@pytest.mark.parametrize(('method_name', 'kind'), EXPORT_WAITS)
def test_an_export_wait_sends_expiration_hours_on_every_poll(
    monkeypatch: MonkeyPatch, method_name: str, kind: str
) -> None:
    import time

    monkeypatch.setattr(time, 'sleep', lambda _seconds: None)
    transport = install_recording_transport(
        monkeypatch, FakeResponse(200, {'status': 'running'}), FakeResponse(200, {'status': 'complete'})
    )

    job = getattr(make_offline_api(), method_name)('job-1', expiration_hours=6)

    assert job == {'status': 'complete'}
    assert [call.url for call in transport.calls] == [f'{V2}/exports/{kind}/job-1?expirationHours=6'] * 2


@pytest.mark.parametrize(('method_name', 'kind'), EXPORT_WAITS)
def test_an_export_wait_without_expiration_hours_sends_no_query(
    monkeypatch: MonkeyPatch, method_name: str, kind: str
) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'status': 'failed'}))

    getattr(make_offline_api(), method_name)('job-1')

    assert transport.calls[0].url == f'{V2}/exports/{kind}/job-1'


@pytest.mark.parametrize('method_name', [name for name, _kind in EXPORT_WAITS])
@pytest.mark.parametrize('hours', [0, 25, True, 1.5, '3'])
def test_an_export_wait_refuses_an_expiration_outside_1_to_24_before_any_request(
    monkeypatch: MonkeyPatch, method_name: str, hours: Any
) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='expiration_hours'):
        getattr(make_offline_api(), method_name)('job-1', expiration_hours=hours)
    assert transport.calls == []


# ---------------------------------------------------------------------------------------------------------------
# 6. Page sizes: forecast wells 1,000, production taxes 5,000
# ---------------------------------------------------------------------------------------------------------------


def test_forecast_wells_are_read_in_pages_of_1000(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_forecast_wells(PROJECT_ID, FORECAST_ID)

    assert transport.calls[0].params['take'] == 1000


def test_project_production_taxes_models_are_read_in_pages_of_5000(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_production_taxes_models(PROJECT_ID)

    assert '/econ-models/production-taxes' in transport.calls[0].url
    assert transport.calls[0].params['take'] == 5000


def test_company_production_taxes_models_are_read_in_pages_of_5000(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_company_production_taxes_models()

    assert transport.calls[0].params['take'] == 5000


def test_other_econ_model_types_keep_pages_of_200(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_capex_models(PROJECT_ID)

    assert transport.calls[0].params['take'] == 200


PRODUCTION_TAXES_FORMS = [
    'ProductionTaxes',
    'productiontaxes',
    'productionTaxes',
    'production-taxes',
    'PRODUCTIONTAXES',
]


@pytest.mark.parametrize('econ_model_type', PRODUCTION_TAXES_FORMS)
def test_the_by_type_reads_find_the_production_taxes_page_size_in_any_form(
    monkeypatch: MonkeyPatch, econ_model_type: str
) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []), FakeResponse(200, []))
    api = make_offline_api()

    api.get_econ_models_by_type(PROJECT_ID, econ_model_type)
    api.get_company_econ_models_by_type(econ_model_type)

    project_call, company_call = transport.calls
    assert project_call.url == f'{V1}/projects/{PROJECT_ID}/econ-models/production-taxes'
    assert company_call.url == f'{V1}/econ-models/production-taxes'
    assert project_call.params['take'] == 5000
    assert company_call.params['take'] == 5000


def test_the_company_by_type_read_keeps_pages_of_200_for_other_types(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_company_econ_models_by_type('capex')

    assert transport.calls[0].params['take'] == 200


# ---------------------------------------------------------------------------------------------------------------
# 7. deleteTypeCurves on the forecast delete
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(('delete_type_curves', 'expected'), [(True, 'true'), (False, 'false')])
def test_delete_forecast_sends_delete_type_curves(
    monkeypatch: MonkeyPatch, delete_type_curves: bool, expected: str
) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_forecast_by_id(PROJECT_ID, FORECAST_ID, delete_type_curves=delete_type_curves)

    (call,) = transport.calls
    assert path_of(call.url) == f'{V1}/projects/{PROJECT_ID}/forecasts/{FORECAST_ID}'
    assert query_of(call.url) == {'deleteTypeCurves': [expected]}


def test_delete_forecast_without_delete_type_curves_sends_no_query(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, DELETED)

    make_offline_api().delete_forecast_by_id(PROJECT_ID, FORECAST_ID)

    assert transport.calls[0].url == f'{V1}/projects/{PROJECT_ID}/forecasts/{FORECAST_ID}'


@pytest.mark.parametrize('value', ['false', 'true', 0, 1, '', 'False', 1.0])
def test_delete_forecast_refuses_a_delete_type_curves_that_is_not_a_bool(monkeypatch: MonkeyPatch, value: Any) -> None:
    # `str(bool('false'))` is `'True'`: a string meant as false would delete every type curve of the forecast.
    transport = install_recording_transport(monkeypatch, DELETED)

    with pytest.raises(ValueError, match='delete_type_curves'):
        make_offline_api().delete_forecast_by_id(PROJECT_ID, FORECAST_ID, delete_type_curves=value)
    assert transport.calls == []


# ---------------------------------------------------------------------------------------------------------------
# 9. get_users_roles: pages of 25 and filters
# ---------------------------------------------------------------------------------------------------------------


def test_users_roles_are_read_in_pages_of_25(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_users_roles()

    assert transport.calls[0].url == f'{V1}/users/roles'
    assert transport.calls[0].params['take'] == 25


def test_users_roles_send_filters(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_users_roles(
        {'userId': WELL_ID, 'email': 'someone@example.com', 'project': PROJECT_ID, 'role': 'Project Administrator'}
    )

    assert query_of(transport.calls[0].url) == {
        'userId': [WELL_ID],
        'email': ['someone@example.com'],
        'project': [PROJECT_ID],
        'role': ['Project Administrator'],
    }


@pytest.mark.parametrize(
    'filters',
    [{'userId': ''}, {'email': '  '}, {'project': PROJECT_ID, 'role': ''}, {'userId': [WELL_ID, ' ']}, {'email': []}],
)
def test_users_roles_refuse_a_blank_filter_value(monkeypatch: MonkeyPatch, filters: Any) -> None:
    # A blank value can be read as no filter: the read would return every user of the company.
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    with pytest.raises(ValueError, match='blank'):
        make_offline_api().get_users_roles(filters)
    assert transport.calls == []


@pytest.mark.parametrize(
    'filters',
    [
        {'userId': 1.5},
        {'email': object()},
        {'role': b'Project Administrator'},
        {'userId': [WELL_ID, 7]},
        {'project': {PROJECT_ID}},
        {'userId': [WELL_ID, None]},
    ],
)
def test_users_roles_refuse_a_filter_value_that_is_not_text_with_value_error(
    monkeypatch: MonkeyPatch, filters: Any
) -> None:
    # A float or an object raised `TypeError` from the blank check; bytes, a set or a list holding a number was
    # sent as its `str()`.
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    with pytest.raises(ValueError, match='filters'):
        make_offline_api().get_users_roles(filters)
    assert transport.calls == []


def test_users_roles_take_an_int_page_filter(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_users_roles({'skip': 25, 'email': 'someone@example.com'})

    assert query_of(transport.calls[0].url) == {'skip': ['25'], 'email': ['someone@example.com']}


def test_users_roles_leave_out_a_filter_that_is_none(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, []))

    make_offline_api().get_users_roles({'userId': None, 'email': 'someone@example.com'})

    assert query_of(transport.calls[0].url) == {'email': ['someone@example.com']}


# ---------------------------------------------------------------------------------------------------------------
# 10. get_econ_runs(add_combo_names=True): a 404 from combo-names is no combo names
# ---------------------------------------------------------------------------------------------------------------

RUNS = [
    {'id': RUN_ID, 'runDate': '2030-01-02', 'status': 'complete'},
    {'id': MODEL_ID, 'runDate': '2030-01-01', 'status': 'failed'},
]


def test_a_run_whose_combo_names_answer_404_lists_no_combo_names(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, [dict(run) for run in RUNS]),
        FakeResponse(200, ['Combo B', 'Combo A']),
        FakeResponse(404, {'name': 'NotFound', 'message': 'no one-liners'}),
    )

    runs = make_offline_api().get_econ_runs(PROJECT_ID, SCENARIO_ID)

    assert [(run['id'], run['comboNames']) for run in runs] == [(RUN_ID, ['Combo A', 'Combo B']), (MODEL_ID, [])]


@pytest.mark.parametrize(
    'body',
    [
        {'name': 'EconRunNotFoundError', 'message': 'Econ run not found'},
        {'code': 'EconRunNotFoundError'},
        {'message': 'EconRunNotFoundError: no econ run with this id'},
    ],
)
def test_a_combo_names_404_that_names_a_missing_run_is_raised(monkeypatch: MonkeyPatch, body: Item) -> None:
    # The run is gone (deleted since the listing): that is not "a run with no combo names".
    import requests

    install_recording_transport(monkeypatch, FakeResponse(200, [dict(RUNS[0])]), FakeResponse(404, body))

    with pytest.raises(requests.HTTPError):
        make_offline_api().get_econ_runs(PROJECT_ID, SCENARIO_ID)


@pytest.mark.parametrize(
    'response',
    [
        FakeResponse(404, {'name': 'NotFound', 'message': 'no one-liners'}),
        FakeResponse(404, {'code': 404, 'message': 'Method does not exist.'}),
        FakeResponse(404, text='<html>not found</html>'),
        FakeResponse(404, text=''),
    ],
)
def test_any_other_combo_names_404_gives_no_combo_names(monkeypatch: MonkeyPatch, response: FakeResponse) -> None:
    install_recording_transport(monkeypatch, FakeResponse(200, [dict(RUNS[0])]), response)

    runs = make_offline_api().get_econ_runs(PROJECT_ID, SCENARIO_ID)

    assert runs[0]['comboNames'] == []


def test_another_combo_names_error_still_fails_the_listing(monkeypatch: MonkeyPatch) -> None:
    import requests

    install_recording_transport(
        monkeypatch,
        FakeResponse(200, [dict(RUNS[0])]),
        FakeResponse(400, {'message': 'bad request'}),
    )

    with pytest.raises(requests.HTTPError):
        make_offline_api().get_econ_runs(PROJECT_ID, SCENARIO_ID)


def test_get_econ_run_combo_names_alone_still_raises_on_404(monkeypatch: MonkeyPatch) -> None:
    import requests

    install_recording_transport(monkeypatch, FakeResponse(404, {'message': 'not found'}))

    with pytest.raises(requests.HTTPError):
        make_offline_api().get_econ_run_combo_names(PROJECT_ID, SCENARIO_ID, RUN_ID)


# ---------------------------------------------------------------------------------------------------------------
# 11. post_forecast_run: settings
# ---------------------------------------------------------------------------------------------------------------


def test_post_forecast_run_sends_settings(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(202, {'jobId': 'job-1'}))
    settings: Item = {'resolution': 'monthly_only', 'overwriteManual': False}

    make_offline_api().post_forecast_run(PROJECT_ID, FORECAST_ID, settings=settings)

    assert transport.calls[0].body == {'settings': settings}


def test_post_forecast_run_sends_configuration_and_settings(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(202, {'jobId': 'job-1'}))

    make_offline_api().post_forecast_run(PROJECT_ID, FORECAST_ID, 'configuration-1', settings={'overwriteManual': True})

    assert transport.calls[0].body == {'configurationId': 'configuration-1', 'settings': {'overwriteManual': True}}


def test_post_forecast_run_with_neither_sends_an_empty_body(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(202, {'jobId': 'job-1'}))

    make_offline_api().post_forecast_run(PROJECT_ID, FORECAST_ID)

    assert transport.calls[0].body == {}
