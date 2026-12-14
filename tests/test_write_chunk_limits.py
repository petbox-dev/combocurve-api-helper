"""Offline checks that each create/upsert route splits a longer body into requests of its record cap.

The caps come from ComboCurve release 48.1 and the C# SDK docs (read 2026-12-08), and the directional batch cap
from a live measurement (2026-12-10, recorded in `directional.py`); a request above the cap
gets a whole-request 400. The 207 of these routes reports each record alone, so a split is safe. No live API.
"""

from collections.abc import Callable
from typing import Any

import pytest
import requests

from combocurve_api_helper import ComboCurveAPI
from tests.http_fakes import FakeResponse, install_recording_transport, make_offline_api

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


def test_a_failed_later_directional_request_raises_after_the_earlier_one_was_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The first request's records stay applied and its envelope is lost with the error (`base.py`, and
    # docs/todo/open/chunked-writes-lose-earlier-envelopes-when-a-later-request-fails.md).
    transport = install_recording_transport(
        monkeypatch, FakeResponse(207, [{'results': ['first']}]), FakeResponse(400, {'name': 'RecordCountError'})
    )

    with pytest.raises(requests.HTTPError):
        make_offline_api().post_directional_surveys_batch(_records(251))

    assert [len(recorded.body) for recorded in transport.calls] == [250, 1]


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
