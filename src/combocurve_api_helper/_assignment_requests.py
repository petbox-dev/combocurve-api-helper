"""The local request checks and filter builders that the scenario and inventory-scenario mixins share.

Pure functions (no I/O, no state): each refuses a bad argument with `ValueError` before any request, or builds the
query filters of a request. They live here, not in `scenarios.py`, so that `InventoryScenarios` does not import
private names from the module of a sibling mixin.
"""

from collections.abc import Sequence
from typing import Optional, Union, cast

from .base import APIBase, ItemList, QueryFilters

# The documented maximum number of `wellIds` across one assignment PUT request (econ-model and model).
MAX_ASSIGNMENT_WELL_IDS = 25_000


def _count_well_ids(data: ItemList) -> int:
    """The number of `wellIds` across the records of `data`. A `wellIds` counts when it is a sequence of ids (a
    list or a tuple, as `_require_assignment_wells` accepts); a record without one, or with a bare `str`,
    counts 0."""
    count = 0
    for record in data:
        well_ids = record.get('wellIds')
        if isinstance(well_ids, Sequence) and not isinstance(well_ids, str):
            count += len(well_ids)
    return count


def _require_assignment_wells(data: ItemList) -> None:
    """
    Refuse an assignment record that names no well: one without `allWells: true` whose `wellIds`
    is absent, empty, a bare `str`, or holds an empty id (an unresolved lookup). Checked for every
    record before any request.
    """
    for index, record in enumerate(data):
        if record.get('allWells') is True:
            continue
        well_ids = record.get('wellIds')
        if not isinstance(well_ids, Sequence):
            raise ValueError(f'data[{index}] must have allWells: true or a non-empty wellIds')
        APIBase._require_id_sequence(cast('Sequence[str]', well_ids), f'data[{index}].wellIds')


def _require_assignment_put(data: ItemList, max_records: int) -> None:
    """The local checks of an assignment PUT, before any request: at least one record, at most
    `max_records` records, and at most `MAX_ASSIGNMENT_WELL_IDS` `wellIds` across them."""
    APIBase._require_records(data, 'assignment record')
    APIBase._require_at_most(len(data), max_records, 'data', 'records')
    APIBase._require_at_most(_count_well_ids(data), MAX_ASSIGNMENT_WELL_IDS, 'data', 'wellIds')


def _require_assignment_delete(data: ItemList, max_records: int) -> None:
    """The local checks of an assignment DELETE, before any request: at least one record, at most
    `max_records` records, and every record names its wells (`_require_assignment_wells`): an empty
    selection would widen the delete."""
    APIBase._require_records(data, 'assignment record')
    APIBase._require_at_most(len(data), max_records, 'data', 'records')
    _require_assignment_wells(data)


def _qualifier_delete_filters(
    econ_names: Union[str, Sequence[str]], qualifier_names: Union[str, Sequence[str]], max_names: int
) -> QueryFilters:
    """The repeated-key filters of a qualifier DELETE, or `ValueError` before any request.

    Both filters are required by the API and always sent together, so this refuses if EITHER is empty
    rather than only when both are. An unresolved lookup yielding '' in one field would otherwise forward
    `?econNames=&qualifierNames=P50` (or the mirror), and a blank filter the API may read as "unfiltered"
    widens the delete past what the caller named: the same ARIES-empty-lookup hazard the well deletes guard
    against, applied per field because both must be present. Each argument is split with `_split_ids` and
    capped at `max_names`; the lists go out as one query key per name (a comma-joined value is read as one
    name).
    """
    if not econ_names or not qualifier_names:
        raise ValueError('Must provide both econ_names and qualifier_names')
    econ_name_list = APIBase._split_ids(econ_names, 'econ_names')
    qualifier_name_list = APIBase._split_ids(qualifier_names, 'qualifier_names')
    APIBase._require_at_most(len(econ_name_list), max_names, 'econ_names', 'names')
    APIBase._require_at_most(len(qualifier_name_list), max_names, 'qualifier_names', 'names')
    return {'econNames': econ_name_list, 'qualifierNames': qualifier_name_list}


def _lookup_table_unassign_filters(
    incremental_index: Optional[int], qualifier_name: Optional[str]
) -> Optional[dict[str, str]]:
    """The `incrementalIndex` / `qualifierName` filters of a lookup-table unassign, or None when neither is
    given. A blank `qualifier_name` is refused: the route could read it as absent and clear the active
    qualifier instead."""
    filters: dict[str, str] = {}
    if incremental_index is not None:
        filters['incrementalIndex'] = str(incremental_index)
    if qualifier_name is not None:
        if not qualifier_name.strip():
            raise ValueError('qualifier_name is blank; pass None to target the active qualifier')
        filters['qualifierName'] = qualifier_name
    return filters or None
