from typing import Optional

from requests import Response

from .base import Item, WriteResponse
from .models import Models

# The only qualifier a general-options assignment carries. The route does not check the name (one that exists
# nowhere also answered 201 and assigned the model; verified live 2026-12-09), and the read-back always says
# `Default`, so every write sends it.
GENERAL_OPTIONS_QUALIFIER_NAME = 'Default'


class GeneralOptionsAssignments(Models):
    """
    Which general-options model a scenario uses (verified live 2026-12-09, dev and production).

    General options are assigned per scenario: each scenario holds exactly one general-options model, with no
    wells and no qualifier column. They are not in the scenario's econ-model assignment grid
    (`get_scenario_econ_model_assignments`) and not in `get_scenario_qualifiers`, so neither shows them. The
    per-type assignment methods of `Models` take wells, which is the wrong shape for this type; use these
    three methods instead.

    An econ run does not record which model it used. Its REST one-liners echo the values the run used
    (`discountDate`, the BOE conversions) but no model id or name and not the discount rates; the one-liner
    export (`post_export_econ_one_liners`, parquet) adds `first_discount_rate` and `second_discount_rate`.
    """

    def get_scenario_general_options_model(self, project_id: str, scenario_id: str) -> Optional[Item]:
        """
        Returns the general-options model the scenario holds, or `None` when it holds none.

        The assignment read takes no scenario filter (`scenarioId` and `scenario` answer 400, and the
        documented `scenarios` filter returned nothing for an assigned model), so this reads every
        general-options model of the project and each one's assignments: one request for the list and one per
        model. A scenario found under more than one model raises `RuntimeError`, because the server holds one
        model per scenario and a second holder means this read cannot say which one a run would use.

        https://docs.api.combocurve.com/api/get-econ-models-assignments-read

        The model, as `get_general_options_models` returns one:
        {
            "id": "string",
            "name": "string",
            "econModelType": "GeneralOptions",
            "mainOptions": {},
            "discountTable": {},
            "boeConversion": {},
            "reportingUnits": {}
        }
        """
        self._require_id(scenario_id, 'scenario_id')
        holders: list[Item] = []
        for model in self.get_general_options_models(project_id):
            url = self.get_econ_model_assignments_by_type_by_id_url(project_id, 'GeneralOptions', str(model['id']))
            if any(row.get('scenario') == scenario_id for row in self._get_items(url)):
                holders.append(model)

        if len(holders) > 1:
            names = ', '.join(f'{holder.get("name")!r} ({holder.get("id")})' for holder in holders)
            raise RuntimeError(f'scenario {scenario_id} is held by more than one general-options model: {names}')
        return holders[0] if holders else None

    def put_scenario_general_options_model(self, project_id: str, scenario_id: str, model_id: str) -> WriteResponse:
        """
        Assigns a general-options model to a scenario, and returns the write envelope (201 `Created` for the
        one record on success).

        **The write replaces the scenario's previous model with no warning.** Read it first with
        `get_scenario_general_options_model` when it may have to be restored. The model must be a
        general-options model of the project: any other id raises `ValueError` before anything is sent.

        https://docs.api.combocurve.com/api/put-econ-model-assignment-upsert

        The write envelope:
        {
            "successCount": 1,
            "failedCount": 0,
            "results": [
                {
                    "status": "Created",
                    "code": 201,
                    "chosenID": "Default"
                }
            ]
        }
        """
        self._require_id(scenario_id, 'scenario_id')
        self._require_general_options_model(project_id, model_id)
        record: Item = {
            'scenario': scenario_id,
            'qualifierName': GENERAL_OPTIONS_QUALIFIER_NAME,
            'allWells': False,
            'wells': [],
        }
        return self.put_econ_model_assignments_by_type_by_id(project_id, 'GeneralOptions', model_id, [record])[0]

    def delete_scenario_general_options_model(self, project_id: str, scenario_id: str, model_id: str) -> Response:
        """
        Removes a general-options model from a scenario and returns the response (204 on dev, with no
        `X-Delete-Count` header). The scenario then holds no general-options model. The model must be a
        general-options model of the project, or `ValueError` is raised before anything is sent.

        https://docs.api.combocurve.com/api/delete-econ-model-assignment-delete
        """
        self._require_id(scenario_id, 'scenario_id')
        self._require_general_options_model(project_id, model_id)
        return self.delete_econ_model_assignments_by_type_by_id(
            project_id, 'GeneralOptions', model_id, scenario_id, qualifier_name=GENERAL_OPTIONS_QUALIFIER_NAME
        )[0]

    @staticmethod
    def _require_id(value: str, name: str) -> None:
        """Refuses a blank id: a route may read it as absent and act on more than the caller meant."""
        if not value.strip():
            raise ValueError(f'{name} must name an object; it is blank')

    def _require_general_options_model(self, project_id: str, model_id: str) -> None:
        """
        Refuses an id that is not a general-options model of the project, so a model of another type (which
        the assignment route would take for its own type) is never written as general options.
        """
        self._require_id(model_id, 'model_id')
        model_ids = {str(model['id']) for model in self.get_general_options_models(project_id)}
        if model_id not in model_ids:
            raise ValueError(f'{model_id} is not a general-options model of project {project_id}')
