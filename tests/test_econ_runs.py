"""Unit tests for econ-run wrappers that carry validation logic (no live API)."""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING

import pytest

from combocurve_api_helper import ComboCurveAPI
from tests.http_fakes import FakeResponse, install_recording_transport, make_offline_api

if TYPE_CHECKING:
    from pytest import MonkeyPatch


def test_monthly_econ_results_requires_columns() -> None:
    # The API rejects a monthly-econ-results request without `columns`
    # ("Columns are required"), so the wrapper validates before calling out.
    api = ComboCurveAPI()
    with pytest.raises(ValueError, match='columns is required'):
        api.get_econ_run_monthly_econ_result_by_id('P', 'S', 'R', [])


def test_the_streamed_monthly_export_reads_through_iter_pages_without_a_deprecation(monkeypatch: MonkeyPatch) -> None:
    # The one internal caller of the deprecated `_get_items_iterator` moved to `iter_pages`.
    install_recording_transport(
        monkeypatch, FakeResponse(200, [{'results': [{'well': 'w1', 'output': {'net_income': 1.0}}]}])
    )

    with warnings.catch_warnings():
        warnings.simplefilter('error', DeprecationWarning)
        pages = list(make_offline_api().get_stream_econ_run_monthly_export('P', 'S', 'R', 'E'))

    assert pages == [[{'well': 'w1', 'net_income': 1.0}]]


def test_the_monthly_export_reads_the_results_of_every_page(monkeypatch: MonkeyPatch) -> None:
    """Each page is one `{results, ...}` object; only the first page's `results` were returned."""
    next_page = '<https://api.combocurve.com/v1/next?skip=2000>; rel="next"'
    install_recording_transport(
        monkeypatch,
        FakeResponse(200, [{'results': [{'well': 'w1', 'output': {'net_income': 1.0}}]}], headers={'Link': next_page}),
        FakeResponse(200, [{'results': [{'well': 'w2', 'output': {'net_income': 2.0}}]}]),
    )

    rows = make_offline_api().get_econ_run_monthly_export('P', 'S', 'R', 'E')

    assert rows == [{'well': 'w1', 'net_income': 1.0}, {'well': 'w2', 'net_income': 2.0}]
