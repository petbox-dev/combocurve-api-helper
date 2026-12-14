"""The shared at-least-one-filter guard for deletes the API refuses to run unfiltered.

Before `APIBase._require_any_filter`, this block was inlined at five sites in two
spellings, and both forwarded empty strings: `chosen_id=''` from an unresolved lookup
paired with a real `data_source` sent `?chosenID=&dataSource=...`, deleting on a filter
the caller never meant. The helper then dropped the empty value, which sent `?dataSource=...`
alone: still a wider delete than the caller named. These tests pin that nothing is sent when
no filter is given, and that a blank filter (empty or only whitespace) is refused, not dropped.
"""

import pytest

from combocurve_api_helper import ComboCurveAPI
from combocurve_api_helper.base import APIBase
from tests.http_fakes import FakeResponse, RecordingTransport, install_responding_transport, make_offline_api

PROJECT_ID = '000000000000000000000001'
WELL_ID = '000000000000000000000002'
SCENARIO_ID = '000000000000000000000003'

# Every delete that guards on "at least one filter", with the keyword arguments that
# scope it and the caller-facing names its error message must list.
GUARDED_DELETES: list[tuple[str, tuple[str, ...], dict[str, str], str]] = [
    ('delete_company_wells', (), {'well_id': WELL_ID}, 'chosen_id, data_source, or well_id'),
    ('delete_project_company_wells', (PROJECT_ID,), {'well_id': WELL_ID}, 'chosen_id, data_source, or well_id'),
    ('delete_project_wells', (PROJECT_ID,), {'well_id': WELL_ID}, 'chosen_id, data_source, or well_id'),
    ('delete_scenarios', (PROJECT_ID,), {'scenario_id': WELL_ID}, 'scenario_name or scenario_id'),
    ('delete_type_curves', (PROJECT_ID,), {'id': WELL_ID}, 'name or id'),
]


Recording = tuple[ComboCurveAPI, RecordingTransport]


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> Recording:
    """An offline client whose every request is recorded and answered with `X-Delete-Count: 1`."""
    transport = install_responding_transport(
        monkeypatch, lambda call: FakeResponse(200, [], headers={'X-Delete-Count': '1'})
    )
    return make_offline_api(), transport


def _urls(transport: RecordingTransport) -> list[str]:
    """The url of every request sent; each must be a DELETE."""
    assert {call.method for call in transport.calls} <= {'DELETE'}
    return [call.url for call in transport.calls]


@pytest.mark.parametrize(('method', 'args', 'valid', 'parameters'), GUARDED_DELETES)
def test_no_filters_raises_and_sends_nothing(
    recording: Recording, method: str, args: tuple[str, ...], valid: dict[str, str], parameters: str
) -> None:
    api, transport = recording

    with pytest.raises(ValueError, match=f'Must provide at least one of {parameters}'):
        getattr(api, method)(*args)

    assert _urls(transport) == []


@pytest.mark.parametrize(('method', 'args', 'valid', 'parameters'), GUARDED_DELETES)
def test_all_filters_empty_raises_and_sends_nothing(
    recording: Recording, method: str, args: tuple[str, ...], valid: dict[str, str], parameters: str
) -> None:
    """`''` must be refused, not forwarded -- the old `(a or b or c) is None` let it pass."""
    api, transport = recording
    empty = dict.fromkeys(valid, '')

    with pytest.raises(ValueError, match='is blank; pass a value or leave it out'):
        getattr(api, method)(*args, **empty)

    assert _urls(transport) == []


@pytest.mark.parametrize(('method', 'args', 'valid', 'parameters'), GUARDED_DELETES)
def test_a_single_valid_filter_is_enough(
    recording: Recording, method: str, args: tuple[str, ...], valid: dict[str, str], parameters: str
) -> None:
    api, transport = recording

    headers = getattr(api, method)(*args, **valid)

    assert len(_urls(transport)) == 1
    assert headers['X-Delete-Count'] == '1'


# The scenario sub-deletes take REQUIRED positional filter strings, so Python already
# refuses a missing filter; the guard's job is to refuse an EMPTY one that would issue an
# unscoped destructive delete. Each entry: method, args carrying an all-empty filter, args
# carrying a valid filter, and the full error-message regex the guard must raise.
SCENARIO_GUARDED_DELETES: list[tuple[str, tuple[str, ...], tuple[str, ...], str]] = [
    (
        'delete_scenario_wells',
        (PROJECT_ID, SCENARIO_ID, ''),
        (PROJECT_ID, SCENARIO_ID, WELL_ID),
        'wells must name at least one id',
    ),
    (
        'delete_scenario_combo',
        (PROJECT_ID, SCENARIO_ID, ''),
        (PROJECT_ID, SCENARIO_ID, 'saved'),
        'saved_name is blank; pass a name',
    ),
    (
        'delete_scenario_qualifiers',
        (PROJECT_ID, SCENARIO_ID, '', ''),
        (PROJECT_ID, SCENARIO_ID, 'oil', 'q1'),
        'Must provide both econ_names and qualifier_names',
    ),
]


@pytest.mark.parametrize(('method', 'empty_args', 'valid_args', 'message'), SCENARIO_GUARDED_DELETES)
def test_scenario_delete_empty_filter_raises_and_sends_nothing(
    recording: Recording, method: str, empty_args: tuple[str, ...], valid_args: tuple[str, ...], message: str
) -> None:
    """An empty filter string on a scenario sub-delete is refused, not sent as `?key=`."""
    api, transport = recording

    with pytest.raises(ValueError, match=message):
        getattr(api, method)(*empty_args)

    assert _urls(transport) == []


@pytest.mark.parametrize(('method', 'empty_args', 'valid_args', 'message'), SCENARIO_GUARDED_DELETES)
def test_scenario_delete_valid_filter_sends_one_request(
    recording: Recording, method: str, empty_args: tuple[str, ...], valid_args: tuple[str, ...], message: str
) -> None:
    api, transport = recording

    getattr(api, method)(*valid_args)

    assert len(_urls(transport)) == 1


@pytest.mark.parametrize('args', [(PROJECT_ID, SCENARIO_ID, '', 'q1'), (PROJECT_ID, SCENARIO_ID, 'oil', '')])
def test_scenario_qualifiers_mixed_empty_is_refused(recording: Recording, args: tuple[str, ...]) -> None:
    """A partially-unresolved lookup ('' in ONE field) must not forward a blank filter
    alongside a real one -- both econNames and qualifierNames are required by the API, so
    a blank either could widen the delete if the API reads it as "unfiltered"."""
    api, transport = recording

    with pytest.raises(ValueError, match='Must provide both econ_names and qualifier_names'):
        api.delete_scenario_qualifiers(*args)

    assert _urls(transport) == []


@pytest.mark.parametrize('blank', ['', '   '])
@pytest.mark.parametrize('method', ['delete_company_wells', 'delete_project_company_wells', 'delete_project_wells'])
def test_a_blank_filter_is_refused_not_dropped(recording: Recording, method: str, blank: str) -> None:
    """The specific hazard: a blank value alongside a real one must neither reach the query nor be dropped.

    Forwarded, it sent `?chosenID=&dataSource=internal`; dropped (through 3.3.1), it sent
    `?dataSource=internal` alone and deleted every well of that data source. Covers all three
    sibling well deletes that share the `chosen_id`/`data_source`/`well_id` guard.
    """
    api, transport = recording
    args = () if method == 'delete_company_wells' else (PROJECT_ID,)

    with pytest.raises(ValueError, match='chosen_id is blank'):
        getattr(api, method)(*args, chosen_id=blank, data_source='internal')

    assert _urls(transport) == []


def test_delete_company_wells_filters_are_keyword_only(recording: Recording) -> None:
    """A stale positional `delete_company_wells(project_id)` must raise, not silently rebind.

    All three filters are `Optional[str]`, so a positional argument would otherwise bind to
    `chosen_id` and issue a real, differently-scoped DELETE. The `*` makes it a `TypeError`.
    """
    api, _transport = recording

    with pytest.raises(TypeError):
        api.delete_company_wells(WELL_ID)  # type: ignore[call-arg]


def test_helper_keys_the_result_by_api_name_and_reports_parameter_names() -> None:
    assert APIBase._require_any_filter(
        {'chosenID': ('chosen_id', ' A '), 'dataSource': ('data_source', None)}, 'x or y'
    ) == {'chosenID': 'A'}

    with pytest.raises(ValueError, match='Must provide at least one of chosen_id, data_source, or well_id'):
        APIBase._require_any_filter(
            {'chosenID': ('chosen_id', None), 'dataSource': ('data_source', None), 'id': ('well_id', None)},
            'chosen_id, data_source, or well_id',
        )

    with pytest.raises(ValueError, match='data_source is blank'):
        APIBase._require_any_filter(
            {'chosenID': ('chosen_id', 'A'), 'dataSource': ('data_source', ' ')}, 'chosen_id, data_source, or well_id'
        )


def test_helper_sends_a_name_key_as_given() -> None:
    assert APIBase._require_any_filter(
        {'name': ('scenario_name', ' Base '), 'id': ('scenario_id', None)}, 'x or y', names={'name'}
    ) == {'name': ' Base '}
