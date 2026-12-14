"""Offline checks that each create/upsert route splits a longer body into requests of its record cap.

The caps come from ComboCurve release 48.1 and the C# SDK docs (read 2026-12-08), and the directional batch cap
from a live measurement (2026-12-10, recorded in `directional.py`); a request above the cap
gets a whole-request 400. The 207 of these routes reports each record alone, so a split is safe. No live API.
"""

import pickle
from collections.abc import Callable
from typing import Any

import pytest
import requests

from combocurve_api_helper import ComboCurveAPI, PartialWriteError
from combocurve_api_helper._transport import _MAX_CONNECTION_RETRIES
from combocurve_api_helper.auth import ComboCurveAuthError
from tests.http_fakes import FakeResponse, StubAuth, install_fake_clock, install_recording_transport, make_offline_api

ECON_MODEL_TYPE = 'Pricing'


def _records(count: int) -> list[dict[str, Any]]:
    return [{'name': f'Sample Record {index}'} for index in range(count)]


# (id, verb, cap, call(api, data))
CASES: list[tuple[str, str, int, Callable[[ComboCurveAPI, Any], Any]]] = [
    ('projects-post', 'POST', 200, lambda api, data: api.post_projects(data)),
    ('directional-surveys-batch-post', 'POST', 250, lambda api, data: api.post_directional_surveys_batch(data)),
    ('elt-post', 'POST', 50, lambda api, data: api.post_embedded_lookup_tables('p1', data)),
    ('elt-put', 'PUT', 50, lambda api, data: api.put_embedded_lookup_tables('p1', data)),
    ('company-elt-post', 'POST', 50, lambda api, data: api.post_company_embedded_lookup_tables(data)),
    ('company-elt-put', 'PUT', 50, lambda api, data: api.put_company_embedded_lookup_tables(data)),
    ('forecast-configurations-post', 'POST', 100, lambda api, data: api.post_forecast_configurations(data)),
    ('forecast-configurations-put', 'PUT', 100, lambda api, data: api.put_forecast_configurations(data)),
    ('forecast-configurations-patch', 'PATCH', 100, lambda api, data: api.patch_forecast_configurations(data)),
    ('ownership-qualifiers-post', 'POST', 500, lambda api, data: api.post_ownership_qualifiers(data)),
    ('ownership-qualifiers-put', 'PUT', 500, lambda api, data: api.put_ownership_qualifiers(data)),
    ('econ-models-post', 'POST', 500, lambda api, data: api.post_econ_models_by_type('p1', ECON_MODEL_TYPE, data)),
    ('econ-models-put', 'PUT', 500, lambda api, data: api.put_econ_models_by_type('p1', ECON_MODEL_TYPE, data)),
    ('pricing-post', 'POST', 500, lambda api, data: api.post_pricing_models('p1', data)),
    ('pricing-put', 'PUT', 500, lambda api, data: api.put_pricing_models('p1', data)),
    ('company-econ-models-post', 'POST', 500, lambda api, data: api.post_company_econ_models_by_type('pricing', data)),
    ('company-econ-models-put', 'PUT', 500, lambda api, data: api.put_company_econ_models_by_type('pricing', data)),
    ('forecasts-post', 'POST', 500, lambda api, data: api.post_forecasts('p1', data)),
    ('forecast-daily-volumes-put', 'PUT', 200, lambda api, data: api.put_forecast_daily_volumes('p1', 'f1', data)),
    ('forecast-monthly-volumes-put', 'PUT', 200, lambda api, data: api.put_forecast_monthly_volumes('p1', 'f1', data)),
    ('scenarios-post', 'POST', 20, lambda api, data: api.post_scenarios('p1', data)),
    ('scenarios-put', 'PUT', 20, lambda api, data: api.put_scenarios('p1', data)),
    ('scenario-combos-post', 'POST', 500, lambda api, data: api.post_scenario_combos('p1', 's1', data)),
    ('scenario-combos-put', 'PUT', 500, lambda api, data: api.put_scenario_combos('p1', 's1', data)),
    ('scenario-qualifiers-post', 'POST', 340, lambda api, data: api.post_scenario_qualifiers('p1', 's1', data)),
    ('scenario-qualifiers-put', 'PUT', 340, lambda api, data: api.put_scenario_qualifiers('p1', 's1', data)),
    ('scenario-lookup-tables-post', 'POST', 500, lambda api, data: api.post_scenario_lookup_tables('p1', data)),
    ('scenario-lookup-tables-put', 'PUT', 500, lambda api, data: api.put_scenario_lookup_tables('p1', data)),
    ('scenario-wells-post', 'POST', 25_000, lambda api, data: api.post_scenario_wells('p1', 's1', data)),
    ('scenario-wells-put', 'PUT', 25_000, lambda api, data: api.put_scenario_wells('p1', 's1', data)),
]


@pytest.mark.parametrize(('verb', 'cap', 'call'), [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_one_record_above_the_cap_goes_as_two_requests(
    monkeypatch: pytest.MonkeyPatch, verb: str, cap: int, call: Callable[[ComboCurveAPI, Any], Any]
) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(207, [{'results': ['first']}]),
        FakeResponse(207, [{'results': ['second']}]),
    )
    data = _records(cap + 1)

    result = call(make_offline_api(), data)

    assert [(recorded.method, len(recorded.body)) for recorded in transport.calls] == [(verb, cap), (verb, 1)]
    assert [record for recorded in transport.calls for record in recorded.body] == data
    assert result == [{'results': ['first']}, {'results': ['second']}]


def test_a_failed_later_directional_request_raises_with_the_earlier_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The first request's records stay applied; the error carries its envelope and the count, so a caller can
    # resume at `data[records_applied:]` (docs/todo/closed/, chunked-writes-lose-earlier-envelopes-...).
    transport = install_recording_transport(
        monkeypatch, FakeResponse(207, [{'results': ['first']}]), FakeResponse(400, {'name': 'RecordCountError'})
    )

    with pytest.raises(requests.HTTPError) as caught:
        make_offline_api().post_directional_surveys_batch(_records(251))

    assert [len(recorded.body) for recorded in transport.calls] == [250, 1]
    error = caught.value
    assert isinstance(error, PartialWriteError)
    assert (error.records_applied, error.records_total) == (250, 251)
    assert error.envelopes == [{'results': ['first']}]
    assert [response.status_code for response in error.responses] == [207]
    assert error.response is not None and error.response.status_code == 400
    assert not error.failed_request_may_have_applied
    assert isinstance(error.__cause__, requests.HTTPError) and not isinstance(error.__cause__, PartialWriteError)
    assert '250 of 251 records' in str(error)


def test_a_500_on_a_later_request_says_the_failed_request_may_have_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(207, [{'results': ['first']}]), FakeResponse(500, {}))

    with pytest.raises(PartialWriteError) as caught:
        make_offline_api().post_scenarios('p1', _records(25))

    assert caught.value.records_applied == 20
    assert caught.value.failed_request_may_have_applied


def test_a_connection_lost_after_a_later_send_keeps_its_requests_type(monkeypatch: pytest.MonkeyPatch) -> None:
    install_recording_transport(
        monkeypatch, FakeResponse(207, [{'results': ['first']}]), requests.ReadTimeout('read timed out')
    )

    with pytest.raises(requests.ReadTimeout) as caught:
        make_offline_api().post_scenarios('p1', _records(25))

    error = caught.value
    assert isinstance(error, PartialWriteError) and isinstance(error, requests.Timeout)
    assert error.records_applied == 20
    assert error.failed_request_may_have_applied
    assert error.envelopes == [{'results': ['first']}]


def test_a_later_request_that_was_never_sent_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_clock(monkeypatch)
    never_sent = [requests.ConnectTimeout('connect timed out') for _ in range(_MAX_CONNECTION_RETRIES + 1)]
    install_recording_transport(monkeypatch, FakeResponse(207, [{'results': ['first']}]), *never_sent)

    with pytest.raises(requests.ConnectTimeout) as caught:
        make_offline_api().post_scenarios('p1', _records(25))

    assert isinstance(caught.value, PartialWriteError)
    assert not caught.value.failed_request_may_have_applied


class _AuthFailingOnFetch(StubAuth):
    """Gives headers for the first `good_fetches` fetches, then raises `error`, as a refused token would."""

    def __init__(self, good_fetches: int, error: Exception) -> None:
        super().__init__()
        self.good_fetches = good_fetches
        self.error = error

    def get_auth_headers(self) -> dict[str, str]:
        headers = super().get_auth_headers()
        if self.fetches > self.good_fetches:
            raise self.error
        return headers


@pytest.mark.parametrize(
    'auth_error', [ComboCurveAuthError('token refused'), requests.ConnectionError('token endpoint unreachable')]
)
def test_an_auth_header_failure_on_a_later_request_says_the_failed_request_was_not_applied(
    monkeypatch: pytest.MonkeyPatch, auth_error: Exception
) -> None:
    # The header fetch comes before the send, so the failed request never reached the server; the batched
    # path (`_transport._chunk_failure_before_send`) reports the same. A connection error of the token
    # endpoint is retried and raised like a lost connection, which must not read as "may have applied".
    install_fake_clock(monkeypatch)
    transport = install_recording_transport(monkeypatch, FakeResponse(207, [{'results': ['first']}]))

    with pytest.raises(PartialWriteError) as caught:
        make_offline_api(_AuthFailingOnFetch(1, auth_error)).post_scenarios('p1', _records(25))

    assert len(transport.calls) == 1
    assert isinstance(caught.value, type(auth_error))
    assert caught.value.records_applied == 20
    assert not caught.value.failed_request_may_have_applied


def test_a_failed_first_request_raises_the_plain_error(monkeypatch: pytest.MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(400, {'name': 'RecordCountError'}))

    with pytest.raises(requests.HTTPError) as caught:
        make_offline_api().post_scenarios('p1', _records(25))

    assert not isinstance(caught.value, PartialWriteError)


def test_a_partial_write_error_survives_pickling(monkeypatch: pytest.MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(207, [{'results': ['first']}]), FakeResponse(500, {}))
    with pytest.raises(PartialWriteError) as caught:
        make_offline_api().post_scenarios('p1', _records(25))

    # Unpickles only the bytes this test just pickled: no outside data.
    copy = pickle.loads(pickle.dumps(caught.value))

    assert type(copy) is type(caught.value)
    assert isinstance(copy, requests.HTTPError)
    assert (copy.records_applied, copy.records_total, copy.envelopes) == (20, 25, [{'results': ['first']}])
    assert copy.failed_request_may_have_applied
    assert str(copy) == str(caught.value)


def test_the_partial_write_type_is_one_class_per_wrapped_type(monkeypatch: pytest.MonkeyPatch) -> None:
    types_seen = []
    for _ in range(2):
        install_recording_transport(monkeypatch, FakeResponse(207, [{'results': []}]), FakeResponse(500, {}))
        with pytest.raises(PartialWriteError) as caught:
            make_offline_api().post_scenarios('p1', _records(25))
        types_seen.append(type(caught.value))

    assert types_seen[0] is types_seen[1]


@pytest.mark.parametrize(('verb', 'cap', 'call'), [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_a_body_at_the_cap_goes_as_one_request(
    monkeypatch: pytest.MonkeyPatch, verb: str, cap: int, call: Callable[[ComboCurveAPI, Any], Any]
) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, [{'results': []}]))

    call(make_offline_api(), _records(cap))

    assert [(recorded.method, len(recorded.body)) for recorded in transport.calls] == [(verb, cap)]


@pytest.mark.parametrize('verb', ['post', 'put'])
def test_econ_model_assignment_writes_refuse_more_than_500_records(monkeypatch: pytest.MonkeyPatch, verb: str) -> None:
    transport = install_recording_transport(monkeypatch)
    api = make_offline_api()
    method = getattr(api, f'{verb}_econ_model_assignments_by_type_by_id')

    with pytest.raises(ValueError, match='at most 500'):
        method('p1', ECON_MODEL_TYPE, 'm1', _records(501))

    assert transport.calls == []


@pytest.mark.parametrize('verb', ['post', 'put'])
def test_econ_model_assignment_writes_send_500_records_as_one_request(
    monkeypatch: pytest.MonkeyPatch, verb: str
) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(207, [{'results': []}]))
    method = getattr(make_offline_api(), f'{verb}_econ_model_assignments_by_type_by_id')

    method('p1', ECON_MODEL_TYPE, 'm1', _records(500))

    assert [len(recorded.body) for recorded in transport.calls] == [500]


@pytest.mark.parametrize(('verb', 'cap', 'call'), [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_an_empty_body_is_refused_before_any_request(
    monkeypatch: pytest.MonkeyPatch, verb: str, cap: int, call: Callable[[ComboCurveAPI, Any], Any]
) -> None:
    transport = install_recording_transport(monkeypatch)

    with pytest.raises(ValueError, match='at least one'):
        call(make_offline_api(), [])

    assert transport.calls == []


@pytest.mark.parametrize('verb', ['post', 'put'])
def test_econ_model_assignment_writes_refuse_an_empty_body(monkeypatch: pytest.MonkeyPatch, verb: str) -> None:
    transport = install_recording_transport(monkeypatch)
    method = getattr(make_offline_api(), f'{verb}_econ_model_assignments_by_type_by_id')

    with pytest.raises(ValueError, match='at least one'):
        method('p1', ECON_MODEL_TYPE, 'm1', [])

    assert transport.calls == []


def test_the_new_group_caps_are_pinned_apart_from_their_constants() -> None:
    """The boundary tests of the new groups build their bodies from the constants, so they would follow a wrong
    value; these literals are the documented caps (ComboCurve 48.1 notes and C# SDK docs, read 2026-12-08)."""
    from combocurve_api_helper import inventory_plans, proposed_wells

    assert inventory_plans.WRITE_CHUNKSIZE == 500
    assert proposed_wells.WRITE_LIMIT == 1000
    assert proposed_wells.GET_LIMIT == 1000
