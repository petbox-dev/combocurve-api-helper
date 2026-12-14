"""The econModelType -> kebab `route` lookup is single-sourced, and the scenario-qualifier url checks `econ_name`
against the types that have qualifiers.

FluidModel is the canary: its PascalCase type (`FluidModel`), camelCase qualifier (`fluidModel`) and kebab route
(`fluid-models`) all differ, and the assignment route refuses anything but the kebab form.
"""

import warnings

import pytest
from pytest import MonkeyPatch

from combocurve_api_helper.base import APIBase
from tests.http_fakes import install_recording_transport, make_offline_api

PROJECT_ID = '000000000000000000000001'
SCENARIO_ID = '000000000000000000000002'
MODEL_ID = '000000000000000000000004'


@pytest.mark.parametrize('econ_model_type', ['FluidModel', 'fluidmodel', 'FLUIDMODEL', 'fluidModel', 'fluid-models'])
def test_fluid_model_resolves_to_its_kebab_route_on_every_builder(econ_model_type: str) -> None:
    api = make_offline_api()
    base = f'{api.API_BASE_URL}/projects/{PROJECT_ID}/econ-models/fluid-models'
    assert api.get_econ_models_by_type_url(PROJECT_ID, econ_model_type) == base
    assert (
        api.get_econ_model_assignments_by_type_by_id_url(PROJECT_ID, econ_model_type, MODEL_ID)
        == f'{base}/{MODEL_ID}/assignments'
    )


def test_the_three_builders_read_one_lookup(monkeypatch: MonkeyPatch) -> None:
    """Replacing the one lookup changes every builder, so there is no second copy."""
    entry = {
        'qualifier': 'probe',
        'econModelType': 'Probe',
        'route': 'probe-route',
        'methodBase': 'probe',
        'hasCrud': True,
        'assignable': True,
        'hasCompanyRoute': True,
        'hasQualifiers': True,
    }
    monkeypatch.setattr(APIBase, '_econ_model_entry', staticmethod(lambda econ_model_type: entry))
    api = make_offline_api()
    assert api.get_econ_models_by_type_url(PROJECT_ID, 'anything').endswith('/econ-models/probe-route')
    assert api.get_econ_model_assignments_by_type_by_id_url(PROJECT_ID, 'anything', MODEL_ID).endswith(
        f'/econ-models/probe-route/{MODEL_ID}/assignments'
    )
    assert api.get_company_econ_models_by_type_url('anything').endswith('/econ-models/probe-route')


@pytest.mark.parametrize('econ_model_type', ['Forecast', 'NotAType'])
def test_a_type_with_no_route_is_refused(econ_model_type: str) -> None:
    with pytest.raises(AssertionError, match='Invalid econ model type'):
        make_offline_api().get_econ_models_by_type_url(PROJECT_ID, econ_model_type)


@pytest.mark.parametrize('econ_name', ['GeneralOptions', 'generalOptions', 'FluidModel', 'fluidModel', 'fluidmodel'])
def test_a_type_without_qualifiers_is_refused(econ_name: str) -> None:
    """The route answered 200 with `{}` for `econName=generalOptions` and `econName=fluidModel` (Provenance on
    `get_scenario_qualifiers_url`). Leaving the name out would read every qualifier of the scenario."""
    with pytest.raises(ValueError, match='has no qualifiers'):
        make_offline_api().get_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID, econ_name)


@pytest.mark.parametrize(
    ('econ_name', 'sent'),
    [
        ('capex', 'capex'),
        ('Capex', 'capex'),
        ('OwnershipReversion', 'ownershipReversion'),
        ('ownershipreversion', 'ownershipReversion'),
        ('PSeries', 'pSeries'),
        ('forecast', 'forecast'),
        ('Escalation', 'escalation'),
        ('depreciation', 'depreciation'),
        ('ownership-reversions', 'ownershipReversion'),
        ('date-settings', 'dates'),
        ('RESERVES-CATEGORIES', 'reservesCategory'),
    ],
)
def test_a_type_with_qualifiers_is_sent_in_its_camel_case_form(econ_name: str, sent: str) -> None:
    api = make_offline_api()
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        url = api.get_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID, econ_name)
    assert url.endswith(f'?econName={sent}')


def test_an_unknown_econ_name_is_refused_with_the_types_that_have_qualifiers() -> None:
    with pytest.raises(ValueError, match='not an econ model name') as caught:
        make_offline_api().get_scenario_qualifiers_url(PROJECT_ID, SCENARIO_ID, 'NotAType')
    message = str(caught.value)
    assert 'ownershipReversion' in message
    assert 'fluidModel' not in message
    assert 'generalOptions' not in message


@pytest.mark.parametrize(
    'econ_name', ['GeneralOptions', 'generalOptions', 'general-options', 'FluidModel', 'fluidModel', 'fluid-models']
)
def test_reading_the_qualifiers_of_a_type_without_qualifiers_gives_an_empty_object_without_a_request(
    monkeypatch: MonkeyPatch, econ_name: str
) -> None:
    """The scenario route answered `{}` for `generalOptions` and `fluidModel` (Provenance on
    `get_scenario_qualifiers_url`), so the read gives that answer without sending it."""
    transport = install_recording_transport(monkeypatch)
    assert make_offline_api().get_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, econ_name) == {}
    assert transport.calls == []


def test_reading_the_qualifiers_of_an_unknown_name_raises(monkeypatch: MonkeyPatch) -> None:
    transport = install_recording_transport(monkeypatch)
    with pytest.raises(ValueError, match='not an econ model name'):
        make_offline_api().get_scenario_qualifiers(PROJECT_ID, SCENARIO_ID, 'NotAType')
    assert transport.calls == []


def test_no_two_econ_model_entries_share_a_name_form() -> None:
    # Every form resolves to one entry, so a name in any form must not belong to two entries.
    forms = [
        form.casefold()
        for entry in APIBase.ECON_MODELS
        for form in {
            entry['econModelType'].casefold(),
            entry['qualifier'].casefold(),
            (entry['route'] or '').casefold(),
        }
        if form
    ]
    assert len(forms) == len(set(forms))


def test_general_options_and_fluid_model_have_no_qualifiers() -> None:
    without = {entry['econModelType'] for entry in APIBase.ECON_MODELS if not entry['hasQualifiers']}
    assert without == {'GeneralOptions', 'FluidModel'}
