"""Scenario-level general-options assignment: the PUT and DELETE it sends, the read through every model, and
the guard that refuses a blank id. No live API."""

import pytest
import requests
from pytest import MonkeyPatch

from combocurve_api_helper import ComboCurveAPI
from combocurve_api_helper.general_options import GeneralOptionsAssignments
from tests.http_fakes import V1, FakeResponse, StubAuth, install_recording_transport

PROJECT_ID = '000000000000000000000001'
SCENARIO_ID = '000000000000000000000002'
OTHER_SCENARIO_ID = '000000000000000000000003'
MODEL_ID = '000000000000000000000004'
OTHER_MODEL_ID = '000000000000000000000005'
LIST_URL = f'{V1}/projects/{PROJECT_ID}/econ-models/general-options'
ASSIGNMENTS_URL = f'{V1}/projects/{PROJECT_ID}/econ-models/general-options/{MODEL_ID}/assignments'
OTHER_ASSIGNMENTS_URL = f'{V1}/projects/{PROJECT_ID}/econ-models/general-options/{OTHER_MODEL_ID}/assignments'
MODEL = {'id': MODEL_ID, 'name': 'Model A', 'econModelType': 'GeneralOptions'}
OTHER_MODEL = {'id': OTHER_MODEL_ID, 'name': 'Model B', 'econModelType': 'GeneralOptions'}
ENVELOPE = {
    'successCount': 1,
    'failedCount': 0,
    'results': [{'status': 'Created', 'code': 201, 'chosenID': 'Default'}],
}


def _api() -> GeneralOptionsAssignments:
    """A client over the stub credentials; every request goes to the recording transport."""
    return GeneralOptionsAssignments(auth=StubAuth())


def _held_by(scenario_id: str) -> FakeResponse:
    """The assignments-read answer for a model that the scenario holds."""
    return FakeResponse(200, [{'scenario': scenario_id, 'qualifierName': 'Default', 'wells': []}])


def test_assign_puts_one_scenario_level_record_to_the_general_options_route(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE))

    result = _api().put_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, MODEL_ID)

    assert result == ENVELOPE
    assert len(transport.calls) == 1
    put = transport.calls[0]
    assert (put.method, put.url) == ('PUT', ASSIGNMENTS_URL)
    assert put.body == [{'scenario': SCENARIO_ID, 'qualifierName': 'Default', 'allWells': False, 'wells': []}]


def test_assign_raises_when_the_server_refuses_a_model_of_another_type(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch, FakeResponse(400, {'name': 'EconTypeMismatch', 'message': 'not general-options'})
    )

    with pytest.raises(requests.HTTPError):
        _api().put_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, OTHER_MODEL_ID)

    assert len(transport.calls) == 1


def test_assign_returns_a_refused_record_in_the_envelope(monkeypatch: MonkeyPatch) -> None:
    refused = {'successCount': 0, 'failedCount': 1, 'results': [{'status': 'Error', 'code': 400}]}
    install_recording_transport(monkeypatch, FakeResponse(207, refused))

    assert _api().put_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, MODEL_ID) == refused


def test_unassign_sends_one_delete_naming_the_model_scenario_and_default_qualifier(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(204, None, headers={'X-Delete-Count': '1'}))

    responses = _api().unassign_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, MODEL_ID)

    assert [response.status_code for response in responses] == [204]
    assert responses[0].headers['X-Delete-Count'] == '1'
    assert len(transport.calls) == 1
    delete = transport.calls[0]
    assert delete.method == 'DELETE'
    assert delete.url == f'{ASSIGNMENTS_URL}?scenarioId={SCENARIO_ID}&qualifierName=Default'
    assert delete.body is None


@pytest.mark.parametrize('blank', ['', '   '])
def test_a_blank_id_is_refused_before_any_request(monkeypatch: MonkeyPatch, blank: str) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='scenario_id'):
        _api().get_scenario_general_options_model(PROJECT_ID, blank)
    with pytest.raises(ValueError, match='scenario_id'):
        _api().put_scenario_general_options_model(PROJECT_ID, blank, MODEL_ID)
    with pytest.raises(ValueError, match='scenario_id'):
        _api().unassign_scenario_general_options_model(PROJECT_ID, blank, MODEL_ID)

    assert transport.calls == []


def test_a_blank_model_id_is_refused_before_any_request(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='model_id'):
        _api().put_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, ' ')
    with pytest.raises(ValueError, match='model_id'):
        _api().unassign_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, ' ')

    assert transport.calls == []


def test_ids_are_sent_without_their_surrounding_whitespace(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, ENVELOPE))

    _api().put_scenario_general_options_model(PROJECT_ID, f' {SCENARIO_ID} ', f' {MODEL_ID} ')

    put = transport.calls[0]
    assert put.url == ASSIGNMENTS_URL
    assert put.body == [{'scenario': SCENARIO_ID, 'qualifierName': 'Default', 'allWells': False, 'wells': []}]


def test_the_scenario_model_is_found_by_reading_every_models_assignments(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, [MODEL, OTHER_MODEL]),
        _held_by(OTHER_SCENARIO_ID),
        _held_by(SCENARIO_ID),
    )

    found = _api().get_scenario_general_options_model(PROJECT_ID, SCENARIO_ID)

    assert found == OTHER_MODEL
    assert [call.url for call in transport.calls] == [LIST_URL, ASSIGNMENTS_URL, OTHER_ASSIGNMENTS_URL]
    assert all(call.method == 'GET' for call in transport.calls)


def test_a_scenario_that_holds_no_model_reads_as_none(monkeypatch: MonkeyPatch) -> None:
    # The route answers an unassigned model with an empty list.
    install_recording_transport(
        monkeypatch, FakeResponse(200, [MODEL, OTHER_MODEL]), FakeResponse(200, []), _held_by(OTHER_SCENARIO_ID)
    )

    assert _api().get_scenario_general_options_model(PROJECT_ID, SCENARIO_ID) is None


def test_a_scenario_held_by_two_models_is_an_error_not_a_guess(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(
        monkeypatch, FakeResponse(200, [MODEL, OTHER_MODEL]), _held_by(SCENARIO_ID), _held_by(SCENARIO_ID)
    )

    with pytest.raises(RuntimeError, match='more than one general-options model'):
        _api().get_scenario_general_options_model(PROJECT_ID, SCENARIO_ID)


def test_a_padded_scenario_id_still_finds_the_holder(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(200, [MODEL]), _held_by(SCENARIO_ID))

    assert _api().get_scenario_general_options_model(PROJECT_ID, f' {SCENARIO_ID} ') == MODEL


def test_unassign_sends_the_ids_without_their_surrounding_whitespace(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(204, None))

    _api().unassign_scenario_general_options_model(PROJECT_ID, f' {SCENARIO_ID} ', f' {MODEL_ID} ')

    assert len(transport.calls) == 1
    assert transport.calls[0].url == f'{ASSIGNMENTS_URL}?scenarioId={SCENARIO_ID}&qualifierName=Default'


def test_the_scenario_general_options_methods_are_on_the_public_client() -> None:
    for method_name in (
        'get_scenario_general_options_model',
        'put_scenario_general_options_model',
        'unassign_scenario_general_options_model',
    ):
        assert hasattr(ComboCurveAPI, method_name), method_name
