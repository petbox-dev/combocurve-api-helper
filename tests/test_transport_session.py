"""The transport sends through one `requests.Session` per thread (`_transport._http_request`), so a run reuses its
connections; the session keeps no cookies and is replaced in a forked process. No live API."""

import gc
import http.client
import io
import os
import pickle
import threading
import weakref
from typing import Any

import pytest
import requests
import requests.adapters
import urllib3

from combocurve_api_helper import _transport
from tests.http_fakes import FakeResponse, install_recording_transport, make_offline_api


class _SessionRecorder:
    """Replaces `requests.Session.request` for one test: records the session each request went through."""

    def __init__(self) -> None:
        self.sessions: list[requests.Session] = []
        self.lock = threading.Lock()

    def __call__(self, session: requests.Session, method: str, url: str, **keywords: Any) -> FakeResponse:
        with self.lock:
            self.sessions.append(session)
        return FakeResponse(200, [])


@pytest.fixture
def session_recorder(monkeypatch: pytest.MonkeyPatch) -> _SessionRecorder:
    recorder = _SessionRecorder()

    # A function, so that it binds as a method and receives the session.
    def request(session: requests.Session, method: str, url: str, **keywords: Any) -> FakeResponse:
        return recorder(session, method, url, **keywords)

    monkeypatch.setattr(requests.Session, 'request', request)
    return recorder


def test_requests_on_one_thread_reuse_one_session(session_recorder: _SessionRecorder) -> None:
    _transport._http_request('get', 'https://example.invalid/one', timeout=(1.0, 1.0))
    _transport._http_request('get', 'https://example.invalid/two', timeout=(1.0, 1.0))

    first, second = session_recorder.sessions
    assert isinstance(first, requests.Session)
    assert first is second


def test_each_thread_has_its_own_session(session_recorder: _SessionRecorder) -> None:
    # `requests` does not document `Session` as thread-safe; the batched-write workers each get their own.
    _transport._http_request('get', 'https://example.invalid/main', timeout=(1.0, 1.0))
    worker = threading.Thread(
        target=_transport._http_request, args=('get', 'https://example.invalid/worker'), kwargs={'timeout': (1.0, 1.0)}
    )
    worker.start()
    worker.join()

    main_session, worker_session = session_recorder.sessions
    assert main_session is not worker_session


def test_a_forked_process_gets_a_new_session(
    monkeypatch: pytest.MonkeyPatch, session_recorder: _SessionRecorder
) -> None:
    # A child process must not share the parent's pooled sockets.
    _transport._http_request('get', 'https://example.invalid/parent', timeout=(1.0, 1.0))
    monkeypatch.setattr(os, 'getpid', lambda: -1)
    _transport._http_request('get', 'https://example.invalid/child', timeout=(1.0, 1.0))

    parent_session, child_session = session_recorder.sessions
    assert parent_session is not child_session


class _OriginalResponse:
    """The `http.client` response that urllib3 wraps, as far as the cookie extraction and the close read it."""

    def __init__(self, message: http.client.HTTPMessage) -> None:
        self.msg = message

    def isclosed(self) -> bool:
        return True

    def close(self) -> None:
        return None


class _SetCookieAdapter(requests.adapters.HTTPAdapter):
    """Answers every request with 200 and a `Set-Cookie`, offline, and records the headers each request carried.
    It builds a real `requests.Response` (`build_response`), so the session's own cookie handling runs."""

    def __init__(self) -> None:
        super().__init__()
        self.sent_headers: list[dict[str, str]] = []

    def send(self, request: requests.PreparedRequest, *arguments: Any, **keywords: Any) -> requests.Response:
        self.sent_headers.append(dict(request.headers))
        message = http.client.HTTPMessage()
        message['Set-Cookie'] = 'session-token=abc; Path=/'
        original = _OriginalResponse(message)
        raw = urllib3.HTTPResponse(
            body=io.BytesIO(b'[]'),
            headers={'Set-Cookie': 'session-token=abc; Path=/', 'Content-Type': 'application/json'},
            status=200,
            preload_content=False,
            original_response=original,  # type: ignore[arg-type]
        )
        return self.build_response(request, raw)


@pytest.fixture
def fresh_thread_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start the test with no session on this thread, and leave none behind."""
    monkeypatch.setattr(_transport, '_thread_sessions', threading.local())


@pytest.mark.usefixtures('fresh_thread_session')
def test_the_session_sends_no_cookie_after_a_set_cookie() -> None:
    # `requests.request` used a new session per call, so a `Set-Cookie` was never sent back; the shared session
    # keeps that behaviour.
    adapter = _SetCookieAdapter()
    _transport._thread_session().mount('https://', adapter)

    _transport._http_request('get', 'https://example.invalid/one', timeout=(1.0, 1.0))
    _transport._http_request('get', 'https://example.invalid/two', timeout=(1.0, 1.0))

    assert len(adapter.sent_headers) == 2
    assert 'Cookie' not in adapter.sent_headers[1]
    assert len(_transport._thread_session().cookies) == 0


@pytest.mark.usefixtures('fresh_thread_session')
def test_a_finished_threads_session_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[requests.Session] = []
    made: list[requests.Session] = []

    def record_close(session: requests.Session) -> None:
        closed.append(session)

    # Patched on the class before the thread makes its session, so the finalizer's bound `close` is this one.
    monkeypatch.setattr(requests.Session, 'close', record_close)
    worker = threading.Thread(target=lambda: made.append(_transport._thread_session()))
    worker.start()
    worker.join()

    assert closed == []
    del worker
    gc.collect()

    assert closed == made


class _FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def fake_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    clock = _FakeClock()
    monkeypatch.setattr(_transport, '_session_clock', clock)
    return clock


@pytest.mark.usefixtures('fresh_thread_session')
@pytest.mark.parametrize('method', ['post', 'put', 'patch', 'delete'])
def test_a_write_after_an_idle_spell_goes_on_a_new_session(
    session_recorder: _SessionRecorder, fake_clock: _FakeClock, method: str
) -> None:
    # A pooled connection dropped while idle fails a write that cannot be sent again; new connections avoid it.
    _transport._http_request('get', 'https://example.invalid/read', timeout=(1.0, 1.0))
    fake_clock.now += _transport._WRITE_IDLE_SECONDS + 1
    _transport._http_request(method, 'https://example.invalid/write', timeout=(1.0, 1.0))

    first, second = session_recorder.sessions
    assert first is not second


@pytest.mark.usefixtures('fresh_thread_session')
def test_the_idle_session_is_closed_before_the_write(
    monkeypatch: pytest.MonkeyPatch, session_recorder: _SessionRecorder, fake_clock: _FakeClock
) -> None:
    closed: list[requests.Session] = []
    monkeypatch.setattr(requests.Session, 'close', lambda session: closed.append(session))
    _transport._http_request('get', 'https://example.invalid/read', timeout=(1.0, 1.0))
    fake_clock.now += _transport._WRITE_IDLE_SECONDS + 1
    _transport._http_request('post', 'https://example.invalid/write', timeout=(1.0, 1.0))

    assert closed == [session_recorder.sessions[0]]


@pytest.mark.usefixtures('fresh_thread_session')
def test_replaced_sessions_leave_one_live_finalizer_for_the_thread(
    monkeypatch: pytest.MonkeyPatch, session_recorder: _SessionRecorder, fake_clock: _FakeClock
) -> None:
    # Each replacement closes the old session; its finalizer must go with it, or a long-lived thread that writes
    # after every idle spell keeps one finalizer (and the closed session it holds) per replacement.
    finalizers: list[Any] = []
    original_finalize = weakref.finalize

    def recording_finalize(obj: Any, func: Any, *args: Any, **kwargs: Any) -> Any:
        finalizer = original_finalize(obj, func, *args, **kwargs)
        finalizers.append(finalizer)
        return finalizer

    monkeypatch.setattr(weakref, 'finalize', recording_finalize)
    replacements = 5
    _transport._http_request('get', 'https://example.invalid/read', timeout=(1.0, 1.0))
    for _ in range(replacements):
        fake_clock.now += _transport._WRITE_IDLE_SECONDS + 1
        _transport._http_request('post', 'https://example.invalid/write', timeout=(1.0, 1.0))

    assert len(set(map(id, session_recorder.sessions))) == replacements + 1
    assert len(finalizers) == replacements + 1
    assert sum(1 for finalizer in finalizers if finalizer.alive) == 1
    for finalizer in finalizers:
        finalizer.detach()  # leave no finalizer of this test on the main thread


@pytest.mark.usefixtures('fresh_thread_session')
def test_a_write_within_the_idle_limit_keeps_the_session(
    session_recorder: _SessionRecorder, fake_clock: _FakeClock
) -> None:
    _transport._http_request('get', 'https://example.invalid/read', timeout=(1.0, 1.0))
    fake_clock.now += _transport._WRITE_IDLE_SECONDS
    _transport._http_request('post', 'https://example.invalid/write', timeout=(1.0, 1.0))

    first, second = session_recorder.sessions
    assert first is second


@pytest.mark.usefixtures('fresh_thread_session')
def test_a_read_after_an_idle_spell_keeps_the_session(
    session_recorder: _SessionRecorder, fake_clock: _FakeClock
) -> None:
    # A GET that fails on a dropped connection is sent again, so it keeps its pooled connection.
    _transport._http_request('post', 'https://example.invalid/write', timeout=(1.0, 1.0))
    fake_clock.now += _transport._WRITE_IDLE_SECONDS * 10
    _transport._http_request('get', 'https://example.invalid/read', timeout=(1.0, 1.0))

    first, second = session_recorder.sessions
    assert first is second


@pytest.mark.usefixtures('fresh_thread_session')
def test_the_idle_time_counts_from_the_end_of_the_last_request_even_when_it_raised(
    monkeypatch: pytest.MonkeyPatch, fake_clock: _FakeClock
) -> None:
    sessions: list[requests.Session] = []

    def request(session: requests.Session, method: str, url: str, **keywords: Any) -> FakeResponse:
        sessions.append(session)
        if url.endswith('/fails'):
            fake_clock.now += _transport._WRITE_IDLE_SECONDS * 10  # a long request that then fails
            raise requests.ReadTimeout('stalled')
        return FakeResponse(200, [])

    monkeypatch.setattr(requests.Session, 'request', request)
    _transport._http_request('get', 'https://example.invalid/read', timeout=(1.0, 1.0))
    with pytest.raises(requests.ReadTimeout):
        _transport._http_request('get', 'https://example.invalid/fails', timeout=(1.0, 1.0))
    _transport._http_request('post', 'https://example.invalid/write', timeout=(1.0, 1.0))

    assert len(set(map(id, sessions))) == 1


def test_the_api_send_goes_through_the_thread_session(session_recorder: _SessionRecorder) -> None:
    make_offline_api()._request_with_retry('get', 'https://example.invalid/projects')

    assert len(session_recorder.sessions) == 1


def test_patching_requests_request_alone_does_not_intercept_the_transport(
    monkeypatch: pytest.MonkeyPatch, session_recorder: _SessionRecorder
) -> None:
    # Why the test doubles patch `_transport._http_request`: the module-level `requests.request` is not used.
    def refuse(*arguments: Any, **keywords: Any) -> None:
        raise AssertionError('requests.request was called')

    monkeypatch.setattr(requests, 'request', refuse)

    make_offline_api()._request_with_retry('get', 'https://example.invalid/projects')

    assert len(session_recorder.sessions) == 1


def test_a_client_pickles_after_it_has_sent_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(200, []))
    api = make_offline_api()
    api._request_with_retry('get', 'https://example.invalid/projects')

    # Unpickles only the bytes this test just pickled: no outside data.
    copy = pickle.loads(pickle.dumps(api))

    install_recording_transport(monkeypatch, FakeResponse(200, [{'id': 'a'}]))
    assert copy._request_with_retry('get', 'https://example.invalid/projects').json() == [{'id': 'a'}]
