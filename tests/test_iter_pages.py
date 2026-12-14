"""`APIBase.iter_pages`, the public page iterator, and its identity with `_get_items_iterator`; and
`APIBase.iter_pages_with_next_link`, which yields each page with the next-page url the server offered."""

from __future__ import annotations

import os
import warnings
from typing import TYPE_CHECKING

import pytest
import requests

from combocurve_api_helper import Page
from tests.http_fakes import FakeResponse, install_recording_transport, make_offline_api

if TYPE_CHECKING:
    from pytest import MonkeyPatch

    from combocurve_api_helper import ComboCurveAPI
    from combocurve_api_helper.base import Item, ItemList
    from tests.http_fakes import RecordingTransport

FIRST_URL = 'https://api.combocurve.com/v1/projects?take=2'
SECOND_URL = 'https://api.combocurve.com/v1/projects?take=2&skip=2'
INTERNAL_HOST_SECOND_URL = 'https://external-api-000000000000.us-central1.run.app/v1/projects?take=2&skip=2'
THIRD_URL = 'https://api.combocurve.com/v1/projects?take=2&skip=4'

FIRST_PAGE: ItemList = [{'id': 'a'}, {'id': 'b'}]
SECOND_PAGE: ItemList = [{'id': 'c'}, {'id': 'd'}]
THIRD_PAGE: ItemList = [{'id': 'e'}]


def link(url: str) -> dict[str, str]:
    return {'Link': f'<{url}>;rel="next"'}


def three_pages(monkeypatch: MonkeyPatch) -> RecordingTransport:
    return install_recording_transport(
        monkeypatch,
        FakeResponse(200, FIRST_PAGE, headers=link(SECOND_URL)),
        FakeResponse(200, SECOND_PAGE, headers=link(THIRD_URL)),
        FakeResponse(200, THIRD_PAGE),
    )


def test_two_pages_are_followed_through_the_link_header(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, FIRST_PAGE, headers=link(SECOND_URL)),
        FakeResponse(200, SECOND_PAGE),
    )

    pages = list(make_offline_api().iter_pages(FIRST_URL))

    assert pages == [FIRST_PAGE, SECOND_PAGE]
    assert [call.url for call in transport.calls] == [FIRST_URL, SECOND_URL]


def test_next_page_keeps_the_request_host_when_link_names_another(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, FIRST_PAGE, headers=link(INTERNAL_HOST_SECOND_URL)),
        FakeResponse(200, SECOND_PAGE),
    )

    list(make_offline_api().iter_pages(FIRST_URL))

    assert transport.calls[1].url == SECOND_URL


def test_stopping_early_sends_only_the_pages_consumed(monkeypatch: MonkeyPatch) -> None:
    transport = three_pages(monkeypatch)

    iterator = make_offline_api().iter_pages(FIRST_URL)
    assert transport.calls == []  # lazy: nothing is sent before the first read
    first = next(iterator)

    assert first == FIRST_PAGE
    assert [call.url for call in transport.calls] == [FIRST_URL]


def test_params_go_to_the_first_request_only(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(
        monkeypatch,
        FakeResponse(200, FIRST_PAGE, headers=link(SECOND_URL)),
        FakeResponse(200, SECOND_PAGE),
    )

    list(make_offline_api().iter_pages('https://api.combocurve.com/v1/projects', {'take': 2}))

    assert transport.calls[0].params == {'take': 2}
    assert not transport.calls[1].params


def test_params_already_in_the_url_are_dropped(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch, FakeResponse(200, FIRST_PAGE))

    list(make_offline_api().iter_pages(FIRST_URL, {'take': 500}))

    assert not transport.calls[0].params


@pytest.mark.filterwarnings('ignore:_get_items_iterator is deprecated:DeprecationWarning')
def test_get_items_iterator_yields_the_same_pages_as_iter_pages(monkeypatch: MonkeyPatch) -> None:
    api: ComboCurveAPI = make_offline_api()
    three_pages(monkeypatch)
    from_public = list(api.iter_pages(FIRST_URL))
    transport = three_pages(monkeypatch)
    from_private = list(api._get_items_iterator(FIRST_URL))

    assert from_private == from_public == [FIRST_PAGE, SECOND_PAGE, THIRD_PAGE]
    assert [call.url for call in transport.calls] == [FIRST_URL, SECOND_URL, THIRD_URL]


def test_get_items_iterator_warns_on_its_first_read_attributed_to_the_caller(monkeypatch: MonkeyPatch) -> None:
    transport = three_pages(monkeypatch)

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter('always')
        iterator = make_offline_api()._get_items_iterator(FIRST_URL)
        assert recorded == []  # lazy: neither a warning nor a request before the first read
        assert transport.calls == []
        first = next(iterator)

    assert first == FIRST_PAGE
    deprecations = [warning for warning in recorded if issubclass(warning.category, DeprecationWarning)]
    assert len(deprecations) == 1
    message = str(deprecations[0].message)
    assert 'iter_pages' in message
    assert 'removed in a 3.x release, not before 2027-01-31' in message
    assert os.path.normcase(deprecations[0].filename) == os.path.normcase(__file__)


def test_get_items_flattens_what_iter_pages_yields(monkeypatch: MonkeyPatch) -> None:
    three_pages(monkeypatch)

    items: list[Item] = make_offline_api()._get_items(FIRST_URL)

    assert [item['id'] for item in items] == ['a', 'b', 'c', 'd', 'e']


def test_a_page_carries_the_next_url_without_sending_the_next_request(monkeypatch: MonkeyPatch) -> None:
    transport = three_pages(monkeypatch)

    iterator = make_offline_api().iter_pages_with_next_link(FIRST_URL)
    assert transport.calls == []  # lazy: nothing is sent before the first read
    first = next(iterator)

    assert first == Page(items=FIRST_PAGE, next_url=SECOND_URL)
    assert [call.url for call in transport.calls] == [FIRST_URL]


def test_the_last_page_has_no_next_url(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(200, FIRST_PAGE))

    pages = list(make_offline_api().iter_pages_with_next_link(FIRST_URL))

    assert pages == [Page(items=FIRST_PAGE, next_url=None)]


def test_the_next_url_keeps_the_request_host_when_link_names_another(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(200, FIRST_PAGE, headers=link(INTERNAL_HOST_SECOND_URL)))

    first = next(make_offline_api().iter_pages_with_next_link(FIRST_URL))

    assert first.next_url == SECOND_URL


def test_the_next_url_is_the_url_the_next_request_is_sent_to(monkeypatch: MonkeyPatch) -> None:
    transport = three_pages(monkeypatch)

    pages = list(make_offline_api().iter_pages_with_next_link('https://api.combocurve.com/v1/projects', {'take': 2}))

    assert [page.items for page in pages] == [FIRST_PAGE, SECOND_PAGE, THIRD_PAGE]
    assert [page.next_url for page in pages] == [SECOND_URL, THIRD_URL, None]
    assert [call.url for call in transport.calls][1:] == [SECOND_URL, THIRD_URL]
    assert transport.calls[0].params == {'take': 2}
    assert not transport.calls[1].params


def test_iter_pages_yields_the_items_of_iter_pages_with_next_link(monkeypatch: MonkeyPatch) -> None:
    api: ComboCurveAPI = make_offline_api()
    three_pages(monkeypatch)
    with_next_url = [page.items for page in api.iter_pages_with_next_link(FIRST_URL)]
    three_pages(monkeypatch)
    from_iter_pages = list(api.iter_pages(FIRST_URL))

    assert from_iter_pages == with_next_url == [FIRST_PAGE, SECOND_PAGE, THIRD_PAGE]


def test_an_http_error_on_the_first_page_raises_before_any_page_is_yielded(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(monkeypatch, FakeResponse(500, {'message': 'boom'}))

    with pytest.raises(requests.HTTPError):
        next(make_offline_api().iter_pages_with_next_link(FIRST_URL))


def test_an_http_error_on_a_later_page_keeps_the_pages_already_yielded(monkeypatch: MonkeyPatch) -> None:
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, FIRST_PAGE, headers=link(SECOND_URL)),
        FakeResponse(500, {'message': 'boom'}),
    )
    iterator = make_offline_api().iter_pages_with_next_link(FIRST_URL)

    first = next(iterator)

    assert first == Page(items=FIRST_PAGE, next_url=SECOND_URL)
    with pytest.raises(requests.HTTPError):
        next(iterator)


def test_a_link_that_is_not_a_url_raises_before_its_page_is_yielded(monkeypatch: MonkeyPatch) -> None:
    # A bad `Link` must stop the listing loudly, never read as "no next page" (a silently short list).
    install_recording_transport(
        monkeypatch, FakeResponse(200, FIRST_PAGE, headers={'Link': '<http://[::1>;rel="next"'})
    )
    iterator = make_offline_api().iter_pages(FIRST_URL)

    with pytest.raises(ValueError, match='Invalid IPv6 URL'):
        next(iterator)
