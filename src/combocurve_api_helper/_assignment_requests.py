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
    `max_records` records, and at most `MAX_ASSIGNMENT_WELL_IDS` `wellIds` across them. An empty `data` is
    refused by the PUT itself (`_request_items_pages_chunks`)."""
    APIBase._require_at_most(len(data), max_records, 'data', 'records')
    APIBase._require_at_most(_count_well_ids(data), MAX_ASSIGNMENT_WELL_IDS, 'data', 'wellIds')


def _require_assignment_delete(data: ItemList, max_records: int) -> None:
    """The local checks of an assignment DELETE, before any request: at least one record, at most
    `max_records` records, every record names its wells (`_require_assignment_wells`), its `model` (a
    non-blank string), and, when it has the key, its `qualifierName` (a non-blank string): a blank or absent
    selector the route may read as no selector would widen the delete. A record without `qualifierName` is
    sent (the route's documented optional field)."""
    APIBase._require_records(data, 'assignment record')
    APIBase._require_at_most(len(data), max_records, 'data', 'records')
    for index, record in enumerate(data):
        model = record.get('model')
        if not isinstance(model, str) or APIBase._is_blank(model):
            raise ValueError(f'data[{index}] must name its model; model is {model!r}')
        if 'qualifierName' in record:
            qualifier_name = record['qualifierName']
            if not isinstance(qualifier_name, str) or APIBase._is_blank(qualifier_name):
                raise ValueError(
                    f'data[{index}].qualifierName is {qualifier_name!r}; name a qualifier or leave the key out'
                )
    _require_assignment_wells(data)


def _qualifier_delete_filters(
    econ_names: Union[str, Sequence[str]], qualifier_names: Union[str, Sequence[str]], max_names: int
) -> QueryFilters:
    """The repeated-key filters of a qualifier DELETE, or `ValueError` before any request.

    Both filters are required by the API and always sent together, so this refuses if EITHER is empty
    rather than only when both are. An unresolved lookup yielding '' in one field would otherwise forward
    `?econNames=&qualifierNames=P50` (or the mirror), and a blank filter the API may read as "unfiltered"
    widens the delete past what the caller named: the same ARIES-empty-lookup hazard the well deletes guard
    against, applied per field because both must be present. `econ_names` is split with `_split_ids`,
    `qualifier_names` with `_split_names` (a sequence kept as given, a comma-joined `str` split and stripped
    around the commas), and each is capped at `max_names`; the lists go out as one query key per name (a
    comma-joined value is read as one name).
    """
    if not econ_names or not qualifier_names:
        raise ValueError('Must provide both econ_names and qualifier_names')
    econ_name_list = APIBase._split_ids(econ_names, 'econ_names')
    qualifier_name_list = APIBase._split_names(qualifier_names, 'qualifier_names')
    APIBase._require_at_most(len(econ_name_list), max_names, 'econ_names', 'names')
    APIBase._require_at_most(len(qualifier_name_list), max_names, 'qualifier_names', 'names')
    return {'econNames': econ_name_list, 'qualifierNames': qualifier_name_list}


def _lookup_table_unassign_filters(
    incremental_index: Optional[int], qualifier_name: Optional[str]
) -> Optional[dict[str, str]]:
    """The `incrementalIndex` / `qualifierName` filters of a lookup-table unassign, or None when neither is
    given. `incremental_index` must be a whole number of 0 or more (`APIBase._require_whole_number`, as the
    econ-model unassign checks it): a `bool` went out as `True`. A blank `qualifier_name` is refused: the route
    could read it as absent and clear the active qualifier instead. A qualifier name is sent as given (a name is
    not stripped)."""
    filters: dict[str, str] = {}
    if incremental_index is not None:
        filters['incrementalIndex'] = str(APIBase._require_whole_number(incremental_index, 'incremental_index', 0))
    if qualifier_name is not None:
        if APIBase._is_blank(qualifier_name):
            raise ValueError('qualifier_name is blank; pass None to target the active qualifier')
        filters['qualifierName'] = qualifier_name
    return filters or None
