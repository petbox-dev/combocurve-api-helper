"""Live round trip for the scenario-level general-options assignment (skip-by-default).

Creates a throwaway general-options model (a copy of an existing one, named with `FIXTURE_PREFIX`), assigns it
to the scenario, reads the scenario's model back, unassigns it, and deletes the model. The scenario's own
model is read first and put back in a `finally`, so the test leaves the scenario as it found it (a scenario
that held none holds none again).

Skipped unless CC_LIVE_TEST=1, ~/.combocurve/dev holds an unzipped ComboCurve credential download, and
CC_DEV_PROJECT_ID and CC_DEV_SCENARIO_ID are set.
"""

from __future__ import annotations

import copy
import os
import uuid
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import pytest

from tests.live_support import FIXTURE_PREFIX, live_tests_enabled

if TYPE_CHECKING:
    from collections.abc import Iterator

    from combocurve_api_helper import ComboCurveAPI

PROJECT_ID = os.environ.get('CC_DEV_PROJECT_ID', '')
SCENARIO_ID = os.environ.get('CC_DEV_SCENARIO_ID', '')

pytestmark = pytest.mark.skipif(
    not live_tests_enabled() or not (PROJECT_ID and SCENARIO_ID),
    reason='requires CC_LIVE_TEST=1, ~/.combocurve/dev credentials, and CC_DEV_PROJECT_ID, CC_DEV_SCENARIO_ID',
)


@contextmanager
def _fixture_model(api: ComboCurveAPI) -> Iterator[str]:
    """A throwaway general-options model copied from the project's first one; deleted on exit."""
    source: Any = api.get_general_options_models(PROJECT_ID)[0]
    body: dict[str, Any] = {
        key: copy.deepcopy(source[key]) for key in ('mainOptions', 'discountTable', 'boeConversion', 'reportingUnits')
    }
    body['name'] = f'{FIXTURE_PREFIX} GO {uuid.uuid4().hex[:8]}'
    body['unique'] = False
    discounts: list[Any] = body['discountTable']['discounts']
    if len(discounts) == 15:  # the 15-read, 16-write discount-row quirk: see `post_general_options_models`
        discounts.insert(0, {'discountTable': 0})
    created: Any = api.post_general_options_models(PROJECT_ID, [body])
    assert created[0]['successCount'] == 1, created
    model_id = str(created[0]['results'][0]['id'])
    try:
        yield model_id
    finally:
        responses = api.delete_general_options_model_by_id(PROJECT_ID, model_id)
        assert responses[0].headers.get('X-Delete-Count') == '1'


def _held_model_id(api: ComboCurveAPI) -> str | None:
    """The id of the general-options model the scenario holds now, or None."""
    model = api.get_scenario_general_options_model(PROJECT_ID, SCENARIO_ID)
    return None if model is None else str(model['id'])


def test_general_options_assign_read_and_unassign_round_trip(dev_api: ComboCurveAPI) -> None:
    original = _held_model_id(dev_api)
    try:
        with _fixture_model(dev_api) as model_id:
            try:
                envelope = dev_api.put_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, model_id)
                assert envelope['successCount'] == 1, envelope
                assert _held_model_id(dev_api) == model_id

                dev_api.unassign_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, model_id)
                assert _held_model_id(dev_api) is None
            finally:
                # Unassign before the fixture deletes the model: `_held_model_id` reads the project's models, so a
                # scenario left on a deleted model would read as holding none, and the restore below would skip it
                # when the scenario held none before.
                if _held_model_id(dev_api) == model_id:
                    dev_api.unassign_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, model_id)
    finally:
        if original is not None and _held_model_id(dev_api) != original:
            dev_api.put_scenario_general_options_model(PROJECT_ID, SCENARIO_ID, original)
    assert _held_model_id(dev_api) == original
