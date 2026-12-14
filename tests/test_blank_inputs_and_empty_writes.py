"""The shared input checks of writes and filtered deletes, refused before any request.

- One blank-id rule: an id or filter value that is empty or only whitespace is blank. A blank filter value is
  refused, not dropped (a dropped filter widens a delete: `chosen_id=''` with a real `data_source` deleted by data
  source alone); a value that is not given (`None`) is omitted. A value that is sent goes out stripped.
- A POST, PUT or PATCH with an empty `data` is refused in `_request_items_pages_chunks` (it was sent with no
  body), and so is a `chunksize` below 1.
- An assignment DELETE record names its `model`, and its `qualifierName` when it has one.
- A single dict passed as the directional-survey batch is refused (it was sent as its key names).
- The type-curve single-object reads and writes answer a list body as `APIBase._send_for_item` does.
"""

import datetime
from typing import Any

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper import ComboCurveAPI
from combocurve_api_helper.base import APIBase
from tests.http_fakes import (
    V1,
    FakeResponse,
    RecordingTransport,
    install_recording_transport,
    install_responding_transport,
    make_offline_api,
)

PROJECT_ID = '000000000000000000000001'
SCENARIO_ID = '000000000000000000000002'
WELL_ID = '000000000000000000000003'
MODEL_ID = '000000000000000000000004'
RUN_ID = '000000000000000000000005'

Recording = tuple[ComboCurveAPI, RecordingTransport]


@pytest.fixture
def recording(monkeypatch: MonkeyPatch) -> Recording:
    """An offline client whose every request is recorded and answered with an empty 200 and `X-Delete-Count: 1`."""
    transport = install_responding_transport(
        monkeypatch, lambda call: FakeResponse(200, [], headers={'X-Delete-Count': '1'})
    )
    return make_offline_api(), transport


# ---------------------------------------------------------------------------------------------------------------
# One blank-id rule
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('value', ['', ' ', '\t \n'])
def test_the_blank_predicate_holds_for_empty_and_whitespace_only(value: str) -> None:
    assert APIBase._is_blank(value)


@pytest.mark.parametrize('value', ['a', ' a ', '0'])
def test_the_blank_predicate_does_not_hold_for_a_value(value: str) -> None:
    assert not APIBase._is_blank(value)


# (method, positional args, keyword args with one blank value next to a real one)
BLANK_FILTER_NEXT_TO_A_REAL_ONE: list[tuple[str, tuple[str, ...], dict[str, str]]] = [
    ('delete_project_wells', (PROJECT_ID,), {'chosen_id': '', 'data_source': 'X'}),
    ('delete_company_wells', (), {'chosen_id': '', 'data_source': 'X'}),
    ('delete_project_company_wells', (PROJECT_ID,), {'chosen_id': '  ', 'data_source': 'X'}),
    ('delete_scenarios', (PROJECT_ID,), {'scenario_name': 'Base', 'scenario_id': ''}),
    ('delete_type_curves', (PROJECT_ID,), {'name': 'Base', 'id': ' '}),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs'), BLANK_FILTER_NEXT_TO_A_REAL_ONE)
def test_a_blank_filter_next_to_a_real_one_is_refused_not_dropped(
    recording: Recording, method: str, args: tuple[str, ...], kwargs: dict[str, str]
) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match='is blank'):
        getattr(api, method)(*args, **kwargs)
    assert transport.calls == []


# (method, positional args, keyword args with only a whitespace id)
WHITESPACE_ONLY_ID: list[tuple[str, tuple[str, ...], dict[str, str]]] = [
    ('delete_scenarios', (PROJECT_ID,), {'scenario_id': '  '}),
    ('delete_type_curves', (PROJECT_ID,), {'id': '  '}),
    ('delete_project_wells', (PROJECT_ID,), {'well_id': '  '}),
    ('delete_company_production_comments', (), {'production_comment_id': '  '}),
    ('delete_project_monthly_productions', (PROJECT_ID,), {'well_id': '  '}),
    ('delete_company_daily_productions', (), {'well_id': ' '}),
]


@pytest.mark.parametrize(('method', 'args', 'kwargs'), WHITESPACE_ONLY_ID)
def test_a_whitespace_only_id_is_refused(
    recording: Recording, method: str, args: tuple[str, ...], kwargs: dict[str, str]
) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match=r'blank|required'):
        getattr(api, method)(*args, **kwargs)
    assert transport.calls == []


@pytest.mark.parametrize(
    ('method', 'args', 'kwargs', 'query'),
    [
        ('delete_scenarios', (PROJECT_ID,), {'scenario_id': f' {SCENARIO_ID} '}, f'?id={SCENARIO_ID}'),
        (
            'delete_project_wells',
            (PROJECT_ID,),
            {'chosen_id': ' A1 ', 'data_source': ' X '},
            '?chosenID=A1&dataSource=X',
        ),
        ('delete_company_production_comments', (), {'production_comment_id': f' {MODEL_ID} '}, f'?id={MODEL_ID}'),
        ('delete_company_monthly_productions', (), {'well_id': f' {WELL_ID} '}, f'?well={WELL_ID}'),
    ],
)
def test_a_padded_filter_value_is_sent_stripped(
    recording: Recording, method: str, args: tuple[str, ...], kwargs: dict[str, str], query: str
) -> None:
    api, transport = recording
    getattr(api, method)(*args, **kwargs)
    (call,) = transport.calls
    assert call.url.endswith(query)


@pytest.mark.parametrize(('start_date', 'end_date'), [('', None), (None, ' '), ('', '')])
def test_a_blank_production_delete_date_is_refused_not_dropped(
    recording: Recording, start_date: Any, end_date: Any
) -> None:
    """A dropped date widens the delete to every date of the well."""
    api, transport = recording
    with pytest.raises(ValueError, match='is blank'):
        api.delete_company_monthly_productions(WELL_ID, start_date=start_date, end_date=end_date)
    assert transport.calls == []


def test_the_by_type_assignment_delete_sends_the_scenario_id_stripped_and_the_qualifier_as_given(
    recording: Recording,
) -> None:
    api, transport = recording
    api.delete_econ_model_assignments_by_type_by_id(
        PROJECT_ID, 'Capex', MODEL_ID, f' {SCENARIO_ID} ', qualifier_name=' Q1 ', wells=[WELL_ID]
    )
    (call,) = transport.calls
    assert f'scenarioId={SCENARIO_ID}&' in call.url
    assert 'qualifierName=%20Q1%20&' in call.url


@pytest.mark.parametrize('blank', ['', '  '])
def test_the_lookup_table_unassign_sends_a_qualifier_as_given_and_refuses_a_blank_one(blank: str) -> None:
    from combocurve_api_helper._assignment_requests import _lookup_table_unassign_filters

    assert _lookup_table_unassign_filters(None, ' Q1 ') == {'qualifierName': ' Q1 '}
    with pytest.raises(ValueError, match='blank'):
        _lookup_table_unassign_filters(None, blank)


# ---------------------------------------------------------------------------------------------------------------
# Names are not ids: refused when blank, sent as given
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('method', 'args', 'kwargs', 'query'),
    [
        ('delete_scenarios', (PROJECT_ID,), {'scenario_name': ' Base '}, '?name=%20Base%20'),
        ('delete_type_curves', (PROJECT_ID,), {'name': ' Base '}, '?name=%20Base%20'),
        ('delete_scenario_combo', (PROJECT_ID, SCENARIO_ID, ' Saved '), {}, '?savedName=%20Saved%20'),
        (
            'delete_scenario_qualifiers',
            (PROJECT_ID, SCENARIO_ID, ['capex'], [' Q1 ']),
            {},
            '?econNames=capex&qualifierNames=%20Q1%20',
        ),
    ],
)
def test_a_name_filter_is_sent_as_given(
    recording: Recording, method: str, args: tuple[Any, ...], kwargs: dict[str, str], query: str
) -> None:
    api, transport = recording
    getattr(api, method)(*args, **kwargs)
    (call,) = transport.calls
    assert call.url.endswith(query)


def test_a_comma_joined_name_list_is_split_and_stripped_around_the_commas(recording: Recording) -> None:
    api, transport = recording
    api.delete_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, 'capex', 'Q1, Q2')
    (call,) = transport.calls
    assert call.url.endswith('?econNames=capex&qualifierNames=Q1&qualifierNames=Q2')


@pytest.mark.parametrize(
    ('method', 'args', 'kwargs'),
    [
        ('delete_scenarios', (PROJECT_ID,), {'scenario_name': '  '}),
        ('delete_type_curves', (PROJECT_ID,), {'name': ''}),
        ('delete_scenario_combo', (PROJECT_ID, SCENARIO_ID, ' '), {}),
        ('delete_scenario_qualifiers', (PROJECT_ID, SCENARIO_ID, ['capex'], ['Q1', ' ']), {}),
    ],
)
def test_a_blank_name_is_refused(
    recording: Recording, method: str, args: tuple[Any, ...], kwargs: dict[str, str]
) -> None:
    api, transport = recording
    with pytest.raises(ValueError):
        getattr(api, method)(*args, **kwargs)
    assert transport.calls == []


# ---------------------------------------------------------------------------------------------------------------
# A value that is not a str is sent as its `str()`, not refused with AttributeError
# ---------------------------------------------------------------------------------------------------------------


def test_a_date_on_a_production_delete_is_sent_as_its_str(recording: Recording) -> None:
    api, transport = recording
    api.delete_company_monthly_productions(WELL_ID, start_date=datetime.date(2024, 1, 31))  # type: ignore[arg-type]
    (call,) = transport.calls
    assert call.url.endswith(f'?well={WELL_ID}&startDate=2024-01-31')


def test_an_int_id_is_sent_as_its_str(recording: Recording) -> None:
    api, transport = recording
    api.delete_scenarios(PROJECT_ID, scenario_id=123)  # type: ignore[arg-type]
    (call,) = transport.calls
    assert call.url.endswith('?id=123')


def test_the_id_helpers_take_an_int() -> None:
    assert APIBase._require_nonblank_id(7, 'model_id') == '7'
    assert APIBase._optional_nonblank(0, 'start') == '0'
    assert APIBase._require_id_sequence([1, ' 2 '], 'ids') == ['1', '2']  # type: ignore[list-item]


# ---------------------------------------------------------------------------------------------------------------
# An id is a str or an int; a name is a str; a NaN is blank
# ---------------------------------------------------------------------------------------------------------------


def test_a_float_nan_is_blank() -> None:
    # A missing cell of a table read with pandas or numpy arrives as NaN; `str(nan)` is `'nan'`, which is not an id.
    assert APIBase._is_blank(float('nan'))


NOT_AN_ID: list[Any] = [True, False, [WELL_ID], (WELL_ID,), b'abc', 1.5, 2.0, float('nan'), {'id': WELL_ID}, object()]


@pytest.mark.parametrize('value', NOT_AN_ID)
def test_an_id_helper_refuses_a_value_that_is_not_a_str_or_an_int_naming_the_keyword(value: Any) -> None:
    with pytest.raises(ValueError, match='model_id'):
        APIBase._require_nonblank_id(value, 'model_id')
    with pytest.raises(ValueError, match='well'):
        APIBase._optional_nonblank(value, 'well')


@pytest.mark.parametrize('value', NOT_AN_ID)
def test_an_id_sequence_refuses_an_element_that_is_not_a_str_or_an_int(value: Any) -> None:
    with pytest.raises(ValueError, match='well_ids'):
        APIBase._require_id_sequence([WELL_ID, value], 'well_ids')
    with pytest.raises(ValueError, match='wells'):
        APIBase._split_ids([WELL_ID, value], 'wells')


@pytest.mark.parametrize('value', NOT_AN_ID)
def test_a_filter_list_refuses_an_element_that_is_not_a_str_or_an_int(recording: Recording, value: Any) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match='well'):
        api.get_company_monthly_productions({'well': [WELL_ID, value]})
    assert transport.calls == []


@pytest.mark.parametrize('value', [True, False])
def test_a_bool_id_is_refused_by_a_public_delete(recording: Recording, value: bool) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match='scenario_id'):
        api.delete_scenarios(PROJECT_ID, scenario_id=value)  # type: ignore[arg-type]
    assert transport.calls == []


@pytest.mark.parametrize('value', [7, 1.5, True, [' Base '], b'Base'])
def test_a_name_helper_refuses_a_value_that_is_not_a_str(value: Any) -> None:
    with pytest.raises(ValueError, match='saved_name'):
        APIBase._require_nonblank_name(value, 'saved_name')
    with pytest.raises(ValueError, match='combo_name'):
        APIBase._optional_nonblank_name(value, 'combo_name')
    with pytest.raises(ValueError, match='qualifier_names'):
        APIBase._split_names(['Q1', value], 'qualifier_names')


def test_a_datetime_on_a_production_delete_is_sent_as_its_str(recording: Recording) -> None:
    api, transport = recording
    when = datetime.datetime(2024, 1, 31, 0, 0)
    api.delete_company_monthly_productions(WELL_ID, end_date=when)  # type: ignore[arg-type]
    (call,) = transport.calls
    assert call.url.endswith(f'?well={WELL_ID}&endDate=2024-01-31%2000%3A00%3A00')


@pytest.mark.parametrize('value', [True, 20240131, 1.5, ['2024-01-31'], b'2024-01-31', float('nan')])
def test_a_production_delete_date_that_is_not_a_str_or_a_date_is_refused(recording: Recording, value: Any) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match='start_date'):
        api.delete_company_monthly_productions(WELL_ID, start_date=value)
    assert transport.calls == []


class _DateNotEqualToItself(datetime.datetime):
    """A stand-in for pandas `NaT`: a `datetime` subclass that is not equal to itself, whose text names no date."""

    def __eq__(self, other: object) -> bool:
        return False

    def __ne__(self, other: object) -> bool:
        return True

    __hash__ = datetime.datetime.__hash__

    def __str__(self) -> str:
        return 'NaT'


NOT_EQUAL_TO_ITSELF: list[Any] = [float('nan'), _DateNotEqualToItself(2024, 1, 31)]


def _not_equal_to_itself_values() -> list[Any]:
    """`NOT_EQUAL_TO_ITSELF`, with `pandas.NaT` when pandas is installed (the package does not depend on it)."""
    try:
        import pandas
    except ImportError:
        return NOT_EQUAL_TO_ITSELF
    return [*NOT_EQUAL_TO_ITSELF, pandas.NaT]


@pytest.mark.parametrize('value', NOT_EQUAL_TO_ITSELF)
def test_a_value_not_equal_to_itself_is_blank(value: Any) -> None:
    assert APIBase._is_blank(value)
    with pytest.raises(ValueError, match='blank'):
        APIBase._optional_nonblank_date(value, 'start_date')


def test_pandas_nat_is_blank() -> None:
    pandas = pytest.importorskip('pandas')
    assert APIBase._is_blank(pandas.NaT)
    with pytest.raises(ValueError, match='blank'):
        APIBase._optional_nonblank_date(pandas.NaT, 'start_date')


@pytest.mark.parametrize('value', _not_equal_to_itself_values())
def test_a_date_not_equal_to_itself_is_refused_by_the_date_filters(recording: Recording, value: Any) -> None:
    # `str(pandas.NaT)` is `'NaT'` and NaT is a `datetime`: it was sent as `startDate=NaT`.
    api, transport = recording
    with pytest.raises(ValueError, match='blank'):
        api.delete_company_monthly_productions(WELL_ID, start_date=value)
    with pytest.raises(ValueError, match='blank'):
        api.delete_project_daily_productions(PROJECT_ID, WELL_ID, end_date=value)
    with pytest.raises(ValueError, match='blank'):
        api.delete_company_production_comments(well_id=WELL_ID, start_date=value, end_date='2024-01-31')
    with pytest.raises(ValueError, match='blank'):
        api.delete_project_production_comments(PROJECT_ID, well_id=WELL_ID, start_date='2024-01-31', end_date=value)
    with pytest.raises(ValueError, match='blank'):
        api.get_econ_run_monthly_econ_result_by_id(PROJECT_ID, SCENARIO_ID, RUN_ID, ['net_income'], start_date=value)
    with pytest.raises(ValueError, match='blank'):
        api.post_econ_run_monthly_export(PROJECT_ID, SCENARIO_ID, RUN_ID, date=value)
    assert transport.calls == []


class _IndexOnly:
    """An integral number that is neither an `int` nor a `numbers.Integral` (as `numpy.int64` is not an `int`): it
    implements `__index__` only, and its `str()` is not its digits."""

    def __init__(self, number: int) -> None:
        self.number = number

    def __index__(self) -> int:
        return self.number

    def __str__(self) -> str:
        return f'_IndexOnly({self.number})'


def _integral_values(number: int) -> list[Any]:
    """`number` as an `__index__` stand-in, and as a `numpy.int64` when numpy is installed."""
    try:
        import numpy
    except ImportError:
        return [_IndexOnly(number)]
    return [_IndexOnly(number), numpy.int64(number)]


@pytest.mark.parametrize('value', _integral_values(7))
def test_an_integral_number_is_an_id_sent_as_its_int_text(value: Any) -> None:
    assert APIBase._require_nonblank_id(value, 'model_id') == '7'
    assert APIBase._optional_nonblank(value, 'well') == '7'
    assert APIBase._require_id_sequence([value, 'a'], 'ids') == ['7', 'a']


@pytest.mark.parametrize('value', _integral_values(7))
def test_an_integral_id_on_a_public_delete_is_sent_as_its_int_text(recording: Recording, value: Any) -> None:
    api, transport = recording
    api.delete_scenarios(PROJECT_ID, scenario_id=value)
    (call,) = transport.calls
    assert call.url.endswith('?id=7')


@pytest.mark.parametrize('value', _integral_values(3))
def test_an_integral_number_is_a_whole_number(value: Any) -> None:
    number = APIBase._require_whole_number(value, 'incremental_index', 0)
    assert number == 3 and type(number) is int


@pytest.mark.parametrize('value', [True, 1.0, '3', _IndexOnly(-1)])
def test_a_whole_number_refuses_a_bool_a_float_a_str_and_a_number_out_of_range(value: Any) -> None:
    with pytest.raises(ValueError, match='incremental_index'):
        APIBase._require_whole_number(value, 'incremental_index', 0)


@pytest.mark.parametrize('record_id', [False, True, None, ' ', 1.5, [MODEL_ID], float('nan')])
def test_a_patch_record_id_that_is_not_an_id_is_refused(monkeypatch: MonkeyPatch, record_id: Any) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, {'results': []}))
    api = make_offline_api()
    with pytest.raises(ValueError, match='id'):
        api.patch_project_inventory_plans(PROJECT_ID, [{'id': record_id, 'name': 'Plan'}])
    with pytest.raises(ValueError, match='id'):
        api.patch_company_shapefiles([{'id': record_id, 'name': 'Layer'}])
    assert transport.calls == []


# ---------------------------------------------------------------------------------------------------------------
# Repeated-key filter lists (`_filter_value_batches`)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('wells', [['', WELL_ID], [WELL_ID, '  '], [WELL_ID] + [' '] + [str(i) for i in range(150)]])
def test_a_blank_element_of_a_filter_list_is_refused(recording: Recording, wells: list[str]) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match='blank'):
        api.get_company_monthly_productions({'well': wells})
    assert transport.calls == []


def test_the_elements_of_a_filter_list_are_sent_stripped(recording: Recording) -> None:
    api, transport = recording
    api.get_company_monthly_productions({'well': [f' {WELL_ID} ', MODEL_ID]})
    (call,) = transport.calls
    assert f'well={WELL_ID}&well={MODEL_ID}' in call.url


def test_a_single_filter_value_is_sent_stripped(recording: Recording) -> None:
    api, transport = recording
    api.get_company_monthly_productions({'well': f' {WELL_ID} '})
    (call,) = transport.calls
    assert f'well={WELL_ID}' in call.url and f'well=%20{WELL_ID}' not in call.url


def test_stripped_duplicates_of_a_long_list_are_read_once(recording: Recording) -> None:
    api, transport = recording
    wells = [str(i) for i in range(100)] + [' 0 ', '0 ']
    api.get_company_monthly_productions({'well': wells})
    assert len(transport.calls) == 1


# ---------------------------------------------------------------------------------------------------------------
# The blank message names the caller's keyword
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('method', 'args', 'kwargs', 'keyword', 'api_key'),
    [
        ('delete_project_wells', (PROJECT_ID,), {'chosen_id': ' ', 'data_source': 'X'}, 'chosen_id', 'chosenID'),
        ('delete_company_wells', (), {'data_source': '', 'well_id': WELL_ID}, 'data_source', 'dataSource'),
        ('delete_scenarios', (PROJECT_ID,), {'scenario_name': ''}, 'scenario_name', "'name'"),
        ('delete_company_production_comments', (), {'well_id': ' '}, 'well_id', "'well'"),
        (
            'delete_project_proposed_wells',
            (PROJECT_ID,),
            {'chosen_id': ' ', 'data_source': 'X'},
            'chosen_id',
            'chosenID',
        ),
    ],
)
def test_the_blank_filter_message_names_the_keyword(
    recording: Recording, method: str, args: tuple[str, ...], kwargs: dict[str, str], keyword: str, api_key: str
) -> None:
    api, _transport = recording
    with pytest.raises(ValueError, match='is blank') as caught:
        getattr(api, method)(*args, **kwargs)
    message = str(caught.value)
    assert message.startswith(keyword)
    assert api_key not in message


# ---------------------------------------------------------------------------------------------------------------
# Empty writes and chunk sizes, in `_request_items_pages_chunks`
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('method', ['post', 'put', 'patch'])
def test_a_write_with_no_records_is_refused_before_any_request(monkeypatch: MonkeyPatch, method: str) -> None:
    """It went out with no body."""
    transport = install_recording_transport(monkeypatch)
    api = make_offline_api()
    with pytest.raises(ValueError, match='at least one record'):
        list(api._request_items_pages_chunks(method, f'{V1}/x', []))
    assert transport.calls == []


def test_a_public_write_with_no_records_is_refused(monkeypatch: MonkeyPatch) -> None:
    """`post_forecast_segment_parameters` had no check of its own and no `chunksize`."""
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='at least one record'):
        make_offline_api().post_forecast_segment_parameters(PROJECT_ID, MODEL_ID, WELL_ID, 'oil', 'best', [])
    assert transport.calls == []


def test_a_delete_with_no_records_still_goes_without_a_body(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(204, None, headers={'X-Delete-Count': '1'}))
    responses = list(make_offline_api()._request_items_pages_chunks('delete', f'{V1}/x/{MODEL_ID}', []))
    assert len(responses) == 1
    (call,) = transport.calls
    assert call.body is None


def test_a_delete_with_no_records_and_a_chunk_size_is_refused(monkeypatch: MonkeyPatch) -> None:
    """A cap with no records sent nothing and returned no envelope, as if the delete had happened."""
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='at least one record'):
        list(make_offline_api()._request_items_pages_chunks('delete', f'{V1}/x/{MODEL_ID}', [], chunksize=5))
    assert transport.calls == []


@pytest.mark.parametrize('chunksize', [0, -1])
def test_a_chunk_size_below_one_is_refused(monkeypatch: MonkeyPatch, chunksize: int) -> None:
    """`chunksize=0` with records sent one request with no body."""
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='chunksize'):
        list(make_offline_api()._request_items_pages_chunks('post', f'{V1}/x', [{'a': 1}], chunksize=chunksize))
    assert transport.calls == []


def test_the_monthly_export_post_goes_without_a_body(monkeypatch: MonkeyPatch) -> None:
    """The one POST that takes no records keeps working once an empty `data` is refused."""
    transport = install_recording_transport(monkeypatch, FakeResponse(200, {'id': 'export-1'}))
    export_id = make_offline_api().post_econ_run_monthly_export(PROJECT_ID, SCENARIO_ID, RUN_ID)
    assert export_id == 'export-1'
    (call,) = transport.calls
    assert call.method == 'POST'
    assert call.body is None


# ---------------------------------------------------------------------------------------------------------------
# Assignment DELETE records
# ---------------------------------------------------------------------------------------------------------------

ASSIGNMENT_DELETES = [
    'delete_scenario_econ_model_assignments',
    'delete_scenario_model_assignments',
    'delete_inventory_scenario_econ_model_assignments',
    'delete_inventory_scenario_model_assignments',
]


@pytest.mark.parametrize('method', ASSIGNMENT_DELETES)
@pytest.mark.parametrize(
    'record',
    [
        {'wellIds': [WELL_ID]},
        {'model': '', 'wellIds': [WELL_ID]},
        {'model': '  ', 'allWells': True},
        {'model': 7, 'wellIds': [WELL_ID]},
        {'model': 'capex', 'qualifierName': '', 'wellIds': [WELL_ID]},
        {'model': 'capex', 'qualifierName': ' ', 'allWells': True},
        {'model': 'capex', 'qualifierName': None, 'allWells': True},
    ],
)
def test_an_assignment_delete_record_without_a_model_or_with_a_blank_qualifier_is_refused(
    recording: Recording, method: str, record: dict[str, Any]
) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match=r'data\[0\]'):
        getattr(api, method)(PROJECT_ID, SCENARIO_ID, [record])
    assert transport.calls == []


@pytest.mark.parametrize('method', ASSIGNMENT_DELETES)
def test_an_assignment_delete_record_without_a_qualifier_is_sent(recording: Recording, method: str) -> None:
    api, transport = recording
    getattr(api, method)(PROJECT_ID, SCENARIO_ID, [{'model': 'capex', 'wellIds': [WELL_ID]}])
    assert len(transport.calls) == 1


# ---------------------------------------------------------------------------------------------------------------
# Directional-survey batch, type-curve single objects
# ---------------------------------------------------------------------------------------------------------------


def test_a_single_dict_passed_as_the_directional_survey_batch_is_refused(recording: Recording) -> None:
    api, transport = recording
    with pytest.raises(ValueError, match='list of directional survey records'):
        api.post_directional_surveys_batch({'chosenID': 'A1', 'dataSource': 'other'})  # type: ignore[arg-type]
    assert transport.calls == []


def test_a_type_curve_read_answers_a_list_body_as_send_for_item_does(monkeypatch: MonkeyPatch) -> None:
    """`_request_one_item` returned `{}` for a list body; `_send_for_item` returns its first object."""
    install_recording_transport(monkeypatch, FakeResponse(200, [{'id': MODEL_ID}]))
    assert make_offline_api().get_type_curve_by_id(PROJECT_ID, MODEL_ID) == {'id': MODEL_ID}


def test_the_type_curve_mixin_has_no_second_single_object_helper() -> None:
    assert not hasattr(ComboCurveAPI, '_request_one_item')
