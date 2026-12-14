__version__ = '3.3.1'

from ._batch import BatchChunk as BatchChunk
from ._batch import BatchProgressCallbackError as BatchProgressCallbackError
from ._batch import BatchWriteResult as BatchWriteResult
from ._partial_write import PartialWriteError as PartialWriteError
from .auth import ComboCurveAuthError as ComboCurveAuthError

# Explicit re-export (`as`) so downstream `mypy --strict`
# (--no-implicit-reexport) sees these public types as exported.
from .base import Item as Item
from .base import ItemList as ItemList
from .base import JsonValue as JsonValue
from .base import Page as Page
from .base import QueryFilters as QueryFilters
from .base import WellFilters as WellFilters
from .base import WriteError as WriteError
from .base import WriteResponse as WriteResponse
from .company_models import CompanyModels
from .directional import Directional
from .econ_runs import EconRuns
from .econ_settings import EconSettings
from .embedded_lookup_tables import EmbeddedLookupTables
from .exports import Exports
from .forecast_configurations import ForecastConfigurations
from .forecast_parameters import FORECAST_PARAMETERS_COLUMNS as FORECAST_PARAMETERS_COLUMNS
from .forecast_parameters import ForecastParametersConverter as ForecastParametersConverter
from .forecast_parameters import forecast_parameters_to_csv as forecast_parameters_to_csv
from .forecast_parameters import forecast_parameters_to_row_dicts as forecast_parameters_to_row_dicts
from .forecast_parameters import write_forecast_parameters_csv as write_forecast_parameters_csv
from .forecasts import Forecasts
from .formations import Formations
from .general_options import GeneralOptionsAssignments
from .inventory_plans import InventoryPlans
from .inventory_scenarios import InventoryScenarios
from .models import Models
from .ownership_qualifiers import OwnershipQualifiers
from .production import Production
from .production_comments import ProductionComments
from .projects import Projects
from .proposed_wells import ProposedWells
from .root import Root
from .scenarios import Scenarios
from .shapefiles import Shapefiles
from .type_curve_conversions import fits_for_put as fits_for_put
from .type_curve_conversions import fits_from_v1 as fits_from_v1
from .type_curve_conversions import fits_to_v1 as fits_to_v1
from .type_curve_conversions import lookup_table_from_v1 as lookup_table_from_v1
from .type_curve_conversions import lookup_table_id_from_v1 as lookup_table_id_from_v1
from .type_curve_conversions import lookup_table_to_v1 as lookup_table_to_v1
from .type_curve_conversions import normalization_for_put as normalization_for_put
from .type_curve_conversions import representative_well_from_v2 as representative_well_from_v2
from .type_curve_conversions import type_curve_to_v1 as type_curve_to_v1
from .type_curve_conversions import volumes_to_v1 as volumes_to_v1
from .type_curves_v1_compatibility import TypeCurvesV1Compatibility
from .well_calcs import WellCalcs
from .wells import Wells


class ComboCurveAPI(
    Root,
    Projects,
    Scenarios,
    Production,
    EconRuns,
    Wells,
    GeneralOptionsAssignments,
    Models,
    CompanyModels,
    Forecasts,
    TypeCurvesV1Compatibility,
    Directional,
    ForecastConfigurations,
    OwnershipQualifiers,
    Exports,
    EmbeddedLookupTables,
    EconSettings,
    ProductionComments,
    Formations,
    Shapefiles,
    WellCalcs,
    ProposedWells,
    InventoryPlans,
    InventoryScenarios,
):
    """
    This class is the primary interface for interacting with the Combo Curve
    API. It inherits all of the API endpoints from the other classes in this
    module. It is intended to be used as a single entrypoint for interacting
    with the ComboCurve API.
    """

    pass
