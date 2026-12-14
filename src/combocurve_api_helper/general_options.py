from typing import Optional

from requests import Response

from .base import Item, ItemList, WriteResponse
from .models import Models

# The only qualifier a general-options assignment carries. The route does not check the name and the read-back
# always says `Default`, so every write sends it.
# Provenance: 2026-12-09. A qualifier name that exists nowhere also answered 201 and assigned the model.
GENERAL_OPTIONS_QUALIFIER_NAME = 'Default'

# The `econModelType` of the one econ-model type this mixin serves (the by-type routes take it as a parameter).
GENERAL_OPTIONS_ECON_MODEL_TYPE = 'GeneralOptions'


class GeneralOptionsAssignments(Models):
    """
    Which general-options model a scenario uses.

    General options are assigned per scenario: each scenario holds exactly one general-options model, with no
    wells and no qualifier column. They are not in the scenario's econ-model assignment grid
    (`get_scenario_econ_model_assignments`) and not in `get_scenario_qualifiers`, so neither shows them. The
    per-type assignment methods of `Models` take wells, which is the wrong shape for this type; use these
    three methods instead.

    An econ run does not record which model it used. Its REST one-liners echo the values the run used
    (`discountDate`, the BOE conversions) but no model id or name and not the discount rates; the one-liner
    export (`post_export_econ_one_liners`, parquet) adds `first_discount_rate` and `second_discount_rate`.
    """

    # Provenance: dev 2026-12-09. A model read with `get_general_options_models` had 15 `discountTable.discounts`
    # rows; posting that body back was refused until a 16th row, `{'discountTable': 0}`, was put first.
    def post_general_options_models(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates general-options models in a project; one 207 envelope per request of up to 500 models.

        **The read and the write disagreed on the discount table in the model probed.** That model read back
        with 15 rows in `discountTable.discounts`, and the write refused its body until it held 16. To create a
        model from such a read, put a first row `{'discountTable': 0}` in front of the 15 read rows. The helper
        does not add it: it does not change a body it is given.
        """
        return self.post_econ_models_by_type(project_id, GENERAL_OPTIONS_ECON_MODEL_TYPE, data)

    # Provenance: 2026-12-09. On the assignment read, `scenarioId` and `scenario` answered 400, and the documented
    # `scenarios` filter returned nothing for an assigned model.
    def get_scenario_general_options_model(self, project_id: str, scenario_id: str) -> Optional[Item]:
        """
        Returns the general-options model the scenario holds, or `None` when it holds none. A scenario still
        assigned to a model that was deleted also reads as `None`: only the project's current models are read.

        The assignment read has no working scenario filter, so this reads every general-options model of the
        project and each one's assignments: one request for the list and one per model. A scenario found under
        more than one model raises `RuntimeError`, because the server holds one model per scenario and a second
        holder means this read cannot say which one a run would use.

        Returns the model as `get_general_options_models` returns one.

        https://docs.api.combocurve.com/api/get-econ-models-assignments-read
        """
        scenario_id = self._require_nonblank_id(scenario_id, 'scenario_id')
        holders: list[Item] = []
        for model in self.get_general_options_models(project_id):
            rows = self.get_econ_model_assignments_by_type_by_id(
                project_id, GENERAL_OPTIONS_ECON_MODEL_TYPE, str(model['id'])
            )
            if any(row.get('scenario') == scenario_id for row in rows or []):
                holders.append(model)

        if len(holders) > 1:
            names = ', '.join(f'{holder.get("name")!r} ({holder.get("id")})' for holder in holders)
            raise RuntimeError(f'scenario {scenario_id} is held by more than one general-options model: {names}')
        return holders[0] if holders else None

    # Provenance: 2026-12-12. A dates model id sent to the general-options assignment route answered 400
    # `EconTypeMismatch`.
    def put_scenario_general_options_model(self, project_id: str, scenario_id: str, model_id: str) -> WriteResponse:
        """
        Assigns a general-options model to a scenario, and returns the write envelope (201 `Created` for the
        one record on success). A refused record is reported in the envelope, not raised: check `failedCount`.

        **The write replaces the scenario's previous model with no warning.** Read it first with
        `get_scenario_general_options_model` when it may have to be restored. The server answered 400
        `EconTypeMismatch` for the id of a dates model, which raises `requests.HTTPError`.

        https://docs.api.combocurve.com/api/put-econ-model-assignment-upsert
        """
        scenario_id = self._require_nonblank_id(scenario_id, 'scenario_id')
        model_id = self._require_nonblank_id(model_id, 'model_id')
        record: Item = {
            'scenario': scenario_id,
            'qualifierName': GENERAL_OPTIONS_QUALIFIER_NAME,
            'allWells': False,
            'wells': [],
        }
        return self.put_econ_model_assignments_by_type_by_id(
            project_id, GENERAL_OPTIONS_ECON_MODEL_TYPE, model_id, [record]
        )[0]

    # Provenance: 2026-12-12. Naming a model B that the scenario does not hold, while it held A, answered 204 and
    # unassigned A; a DELETE on a scenario that held nothing also answered 204 with X-Delete-Count 1. The same route
    # for capex (same day) does check the id: naming a capex model the wells do not hold answered 204 with
    # X-Delete-Count 0 and unassigned nothing, with `wells` and with `allWells=true`.
    def unassign_scenario_general_options_model(
        self, project_id: str, scenario_id: str, model_id: str
    ) -> list[Response]:
        """
        Unassigns the scenario's general-options model; the model itself is not deleted. `model_id` names the
        model in the route (see below). Returns the one response (204) in a list, as
        `delete_econ_model_assignments_by_type_by_id` does.

        **ComboCurve did not check `model_id` against the model the scenario holds in the probe** (unlike the
        same route for capex): it unassigned whichever general-options model the scenario held, and answered 204
        with `X-Delete-Count: 1` when the scenario held none. Read the held model with
        `get_scenario_general_options_model` first when that matters.

        https://docs.api.combocurve.com/api/delete-econ-model-assignment-delete
        """
        scenario_id = self._require_nonblank_id(scenario_id, 'scenario_id')
        model_id = self._require_nonblank_id(model_id, 'model_id')
        return self.delete_econ_model_assignments_by_type_by_id(
            project_id,
            GENERAL_OPTIONS_ECON_MODEL_TYPE,
            model_id,
            scenario_id,
            qualifier_name=GENERAL_OPTIONS_QUALIFIER_NAME,
        )
