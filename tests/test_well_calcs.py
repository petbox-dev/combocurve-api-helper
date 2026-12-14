"""Well calcs runs (company and project scope): verb, url, body, local refusals and the wait. No live API."""

from typing import Any

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper.well_calcs import WELL_CALCS_RUN_LIMIT, WellCalcs
from tests.http_fakes import V1, FakeResponse, StubAuth, install_fake_clock, install_recording_transport, object_ids

PROJECT_ID = '000000000000000000000001'
JOB_ID = '000000000000000000000003'
WELLS = object_ids(2)
COMPANY_RUN_URL = f'{V1}/well-calcs/run'
PROJECT_RUN_URL = f'{V1}/projects/{PROJECT_ID}/well-calcs/run'


def _api() -> WellCalcs:
    return WellCalcs(auth=StubAuth())


def test_urls() -> None:
    api = _api()
    assert api.post_well_calcs_run_url() == COMPANY_RUN_URL
    assert api.get_well_calcs_run_status_url(JOB_ID) == f'{COMPANY_RUN_URL}/{JOB_ID}'
    assert api.post_project_well_calcs_run_url(PROJECT_ID) == PROJECT_RUN_URL
    assert api.get_project_well_calcs_run_status_url(PROJECT_ID, JOB_ID) == f'{PROJECT_RUN_URL}/{JOB_ID}'


@pytest.mark.parametrize('scope', ['company', 'project'])
def test_run_posts_one_request_and_returns_the_job(monkeypatch: MonkeyPatch, scope: str) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(202, {'jobId': JOB_ID}))
    api = _api()
    if scope == 'company':
        job = api.post_well_calcs_run(WELLS)
    else:
        job = api.post_project_well_calcs_run(PROJECT_ID, WELLS)
    [call] = recorder.calls
    expected_url = COMPANY_RUN_URL if scope == 'company' else PROJECT_RUN_URL
    assert (call.method, call.url, call.body) == ('POST', expected_url, {'wells': WELLS})
    assert job == {'jobId': JOB_ID}


def test_run_sends_the_resolution_when_given(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(202, {'jobId': JOB_ID}))
    _api().post_well_calcs_run(WELLS, resolution='daily_preference')
    assert recorder.calls[0].body == {'wells': WELLS, 'resolution': 'daily_preference'}


def test_run_of_exactly_the_limit_is_one_request(monkeypatch: MonkeyPatch) -> None:
    recorder = install_recording_transport(monkeypatch, FakeResponse(202, {'jobId': JOB_ID}))
    _api().post_well_calcs_run(object_ids(WELL_CALCS_RUN_LIMIT))
    [call] = recorder.calls
    assert len(call.body['wells']) == WELL_CALCS_RUN_LIMIT


@pytest.mark.parametrize(
    ('wells', 'resolution', 'message'),
    [
        ([], None, 'non-empty'),
        ([''], None, 'non-empty'),
        (['a', ' '], None, 'non-empty'),
        ('abc', None, 'not a str'),
        (object_ids(WELL_CALCS_RUN_LIMIT + 1), None, 'at most 1000'),
        (WELLS, 'weekly', 'resolution'),
    ],
)
@pytest.mark.parametrize('scope', ['company', 'project'])
def test_run_refuses_before_sending(
    monkeypatch: MonkeyPatch, scope: str, wells: Any, resolution: Any, message: str
) -> None:
    recorder = install_recording_transport(monkeypatch)
    api = _api()
    with pytest.raises(ValueError, match=message):
        if scope == 'company':
            api.post_well_calcs_run(wells, resolution)
        else:
            api.post_project_well_calcs_run(PROJECT_ID, wells, resolution)
    assert recorder.calls == []


@pytest.mark.parametrize('scope', ['company', 'project'])
def test_status_returns_the_one_job(monkeypatch: MonkeyPatch, scope: str) -> None:
    job = {'jobId': JOB_ID, 'status': 'successful', 'progress': 100, 'result': {'wellCount': 2}}
    recorder = install_recording_transport(monkeypatch, FakeResponse(200, job))
    api = _api()
    if scope == 'company':
        got = api.get_well_calcs_run_status(JOB_ID)
        expected_url = f'{COMPANY_RUN_URL}/{JOB_ID}'
    else:
        got = api.get_project_well_calcs_run_status(PROJECT_ID, JOB_ID)
        expected_url = f'{PROJECT_RUN_URL}/{JOB_ID}'
    assert [(call.method, call.url) for call in recorder.calls] == [('GET', expected_url)]
    assert got == job


@pytest.mark.parametrize('scope', ['company', 'project'])
def test_wait_polls_until_the_job_is_final(monkeypatch: MonkeyPatch, scope: str) -> None:
    clock = install_fake_clock(monkeypatch)
    recorder = install_recording_transport(
        monkeypatch,
        FakeResponse(200, {'jobId': JOB_ID, 'status': 'pending', 'progress': 0}),
        FakeResponse(200, {'jobId': JOB_ID, 'status': 'running', 'progress': 50}),
        FakeResponse(200, {'jobId': JOB_ID, 'status': 'successful', 'progress': 100}),
    )
    api = _api()
    if scope == 'company':
        job = api.wait_for_well_calcs_run(JOB_ID, poll_seconds=1.0)
    else:
        job = api.wait_for_project_well_calcs_run(PROJECT_ID, JOB_ID, poll_seconds=1.0)
    assert job['status'] == 'successful'
    assert len(recorder.calls) == 3
    assert clock.sleeps == [1.0, 1.5]  # the first pause is `poll_seconds`; each grows by half


def test_wait_times_out(monkeypatch: MonkeyPatch) -> None:
    install_fake_clock(monkeypatch)
    install_recording_transport(monkeypatch, *[FakeResponse(200, {'jobId': JOB_ID, 'status': 'running'})] * 10)
    with pytest.raises(TimeoutError):
        _api().wait_for_well_calcs_run(JOB_ID, timeout_seconds=2.0, poll_seconds=1.0)
