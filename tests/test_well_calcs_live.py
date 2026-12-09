"""Live dev well calcs runs (skip-by-default): one run on one company well and one on one project well.

A run only recalculates the calculated headers of the wells it names; nothing is created, so there is nothing to
clean up. Skipped unless CC_LIVE_TEST=1 and ~/.combocurve/dev holds an unzipped credential download; the project
run also needs CC_DEV_PROJECT_ID (no default: a real id must not sit in this public repo).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from tests.live_support import LIVE_TEST_SKIP_REASON, live_tests_enabled

if TYPE_CHECKING:
    from combocurve_api_helper import ComboCurveAPI

PROJECT_ID = os.environ.get('CC_DEV_PROJECT_ID', '')

pytestmark = pytest.mark.skipif(not live_tests_enabled(), reason=LIVE_TEST_SKIP_REASON)


def test_company_run_finishes_successfully(dev_api: ComboCurveAPI) -> None:
    wells = next(dev_api.iter_pages(dev_api.get_company_wells_url({'take': '1'})), [])
    if not wells:
        pytest.skip('the dev company has no well')
    job = dev_api.post_well_calcs_run([str(wells[0]['id'])], resolution='monthly_only')
    final = dev_api.wait_for_well_calcs_run(str(job['jobId']), timeout_seconds=120.0)
    assert final['status'] == 'successful'
    assert final['result'] == {'wellCount': 1}


@pytest.mark.skipif(not PROJECT_ID, reason='requires CC_DEV_PROJECT_ID')
def test_project_run_takes_project_well_ids(dev_api: ComboCurveAPI) -> None:
    wells = next(dev_api.iter_pages(dev_api.get_project_wells_url(PROJECT_ID, {'take': '1'})), [])
    if not wells:
        pytest.skip('the dev project has no well')
    job = dev_api.post_project_well_calcs_run(PROJECT_ID, [str(wells[0]['id'])])
    final = dev_api.wait_for_project_well_calcs_run(PROJECT_ID, str(job['jobId']), timeout_seconds=120.0)
    assert final['status'] == 'successful'
    assert final['result'] == {'wellCount': 1}
