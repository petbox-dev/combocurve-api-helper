"""Deprecated v1 type-curve behavior kept on the v2 routes for transition.

Kept until at least 2027-01-31, then removed in a 3.x release
(docs/todo/open/type-curve-v1-wrappers-outlive-the-v1-api.md). To remove: delete this module
and put `TypeCurves` back in `ComboCurveAPI`'s bases. Every method here warns once per call with `_deprecation_message`.
The class works only composed with `Forecasts` (the representative-fit wrappers read forecast outputs).
"""

from __future__ import annotations

import copy
from types import MappingProxyType
from typing import TYPE_CHECKING, TypeVar, cast

import requests

from ._deprecation import warn_deprecated
from ._partial_write import PartialWriteError
from ._transport import _HeaderFetch, _request_was_never_sent, _status_may_have_applied
from .base import WELL_FILTER_LIMIT, Item, ItemList, WriteError, WriteResponse
from .forecasts import GET_LIMIT_OUTPUTS_ARIES
from .type_curve_conversions import (
    PHASES,
    fits_from_v1,
    lookup_table_from_v1,
    lookup_table_id_from_v1,
    lookup_table_uses_v1_fields,
    representative_well_from_v2,
    volumes_to_v1,
)
from .typecurves import TYPE_CURVE_BATCH_LIMIT, TypeCurves, _error_name

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from requests.structures import CaseInsensitiveDict

    from .base import QueryFilters

# Representative wells carry no timestamps; name then well id. The id key is `wellId`, not `id`.
_REP_WELL_SORT_ORDER: Mapping[str, int] = MappingProxyType({'wellName': 0, 'wellId': 1})
# The names this module used for the forecast-outputs `well` cap and page size through 3.2.0. The outputs
# are now read with `forecasts.py`'s page size (`GET_LIMIT_OUTPUTS_ARIES`, 1,000; it was 200 here) and
# `base.WELL_FILTER_LIMIT` values per request; both names stay bound because this module is public.
FORECAST_OUTPUTS_WELLS_PER_REQUEST = WELL_FILTER_LIMIT
FORECAST_OUTPUTS_GET_LIMIT = GET_LIMIT_OUTPUTS_ARIES
_V1_TYPE_CURVE_ONLY_FIELDS = ('fits', 'regressionType', 'normalizations')
_ResultType = TypeVar('_ResultType')


def _deprecation_message(method_name: str, replacement: str) -> str:
    return (
        f'`{method_name}` is a v1 type-curve method kept for transition; it is removed in a 3.x '
        f'release, not before 2027-01-31. Use {replacement}.'
    )


def _has_v1_type_curve_fields(record: Item) -> bool:
    return any(field in record for field in _V1_TYPE_CURVE_ONLY_FIELDS)


def _is_success_code(code: object) -> bool:
    return isinstance(code, int) and 200 <= code < 300


def _is_lookup_table_not_found(error: requests.HTTPError) -> bool:
    return (
        error.response is not None
        and error.response.status_code == 404
        and _error_name(error.response) == 'LookupTableNotFoundError'
    )


def _stage_failure_result(error: Exception, stage: str, location: str, *, may_have_applied: bool | None = None) -> Item:
    """A failed result for a stage whose request failed as a whole. Every stage is a write, so `mayHaveApplied`
    follows the batched writes (`_transport._send_batch_chunk`): True for a 5xx, for a connection lost after
    the request was sent and for an error that is not a `requests` error (when it came is not known), False for a
    4xx and for a request that was never sent. `may_have_applied` overrides it (the failed request of a split
    write, from its `PartialWriteError`)."""
    response = error.response if isinstance(error, requests.HTTPError) else None
    if response is not None:
        status, message = response.status_code, _error_message(response)
        applied = _status_may_have_applied(status, 'post')
    else:
        status, message = 0, f'{type(error).__name__}: {error}'
        applied = not _request_was_never_sent(error) if isinstance(error, requests.RequestException) else True
    return {
        'status': 'Error',
        'code': status,
        'errors': [{'name': f'{stage}Error', 'message': message, 'location': location}],
        'mayHaveApplied': applied if may_have_applied is None else may_have_applied,
    }


def _not_sent_result(error: Exception, stage: str, location: str) -> Item:
    """The result of a record whose request was never sent, because an earlier request of its stage failed:
    nothing reached the server, so `mayHaveApplied` is False and it can be sent again."""
    return {
        'status': 'Error',
        'code': 0,
        'errors': [
            {
                'name': f'{stage}NotSent',
                'message': f'not sent: an earlier request of this stage failed ({type(error).__name__}: {error})',
                'location': location,
            }
        ],
        'mayHaveApplied': False,
    }


def _unreadable_answer_result(stage: str, location: str) -> Item:
    """The result of a record whose request was answered with a success status but whose envelope could not be
    read (or could not be matched to the records): the server took the request, so the record may have been
    written."""
    return {
        'status': 'Error',
        'code': 0,
        'errors': [
            {
                'name': f'{stage}UnreadableAnswer',
                'message': (
                    "the server's answer to this record's request was unreadable: the server may have applied it"
                ),
                'location': location,
            }
        ],
        'mayHaveApplied': True,
    }


def _readable_envelope(response: requests.Response) -> WriteResponse | None:
    """The 207 envelope of one stage response, or None when its body is not JSON or holds no envelope (an object
    with a `results` list, alone or as the one element of a list)."""
    try:
        decoded: object = response.json()
    except ValueError:
        return None
    if isinstance(decoded, list) and len(decoded) == 1:
        decoded = decoded[0]
    if not isinstance(decoded, dict) or not isinstance(decoded.get('results'), list):
        return None
    return cast('WriteResponse', decoded)


def _place_stage_responses(
    responses: Sequence[requests.Response],
    positions: Sequence[int],
    stage: str,
    results: list[Item | None],
    general_errors: list[WriteError],
) -> None:
    """Put the answers of a stage's requests back at the input positions they were sent for: request k carried
    the records `positions[k * TYPE_CURVE_BATCH_LIMIT:(k + 1) * TYPE_CURVE_BATCH_LIMIT]`.

    A response that cannot be read (`_readable_envelope`) is not skipped: skipping it would pair every later
    envelope with the records of the request before it. That record and every one after it in `positions` gets
    `_unreadable_answer_result` (`mayHaveApplied` True), the readable envelopes after it included, since their
    pairing is no longer certain. The same holds for every position when the number of responses is not one per
    request (a `Link` page of a write), which breaks the pairing from the start. A readable envelope whose
    `results` list differs in length from its request's records is `_batch`'s length rule (`_place_results`):
    every record of that request gets `_unpaired_result` (`mayHaveApplied` True, `code` 0), with no positional
    pairing; the other requests' envelopes are still placed, since response k answers request k."""
    request_count = -(-len(positions) // TYPE_CURVE_BATCH_LIMIT)
    placed = 0
    if len(responses) == request_count:
        for response in responses:
            envelope = _readable_envelope(response)
            if envelope is None:
                break
            request_positions = positions[placed : placed + TYPE_CURVE_BATCH_LIMIT]
            _place_results(envelope, request_positions, stage, results, general_errors)
            placed += len(request_positions)
    for position in positions[placed:]:
        results[position] = _unreadable_answer_result(stage, f'[{position}]')


def _place_stage_failure(
    error: Exception,
    stage: str,
    positions: Sequence[int],
    results: list[Item | None],
    general_errors: list[WriteError],
    *,
    failed_before_send: bool = False,
) -> None:
    """Record a stage whose requests raised. `positions` are the input positions of the stage's own records, in
    the order they were sent (the creates, or the updates, of a mixed `put_type_curves`).

    A `PartialWriteError` (a split write whose later request failed, whatever exception type it wraps) keeps the
    answers of the requests that were answered. Its `records_applied` counts within the stage's own records, so
    those answers go to `positions[:records_applied]` (`_place_stage_responses`, read from `responses`). The failed
    request's records, `positions[records_applied:records_applied + TYPE_CURVE_BATCH_LIMIT]`, get the failure with
    `mayHaveApplied` from `failed_request_may_have_applied`. Any other error, of any type, is the stage's first
    request failing: its records get the failure (`_stage_failure_result`: `mayHaveApplied` True for an error that
    is not a `requests` error), with `mayHaveApplied` False when `failed_before_send` (the auth-header fetch raised,
    so nothing was sent, as in `_transport._send_batch_chunk`). The records after the failed request were never
    sent: `_not_sent_result`, `mayHaveApplied` False."""
    if isinstance(error, PartialWriteError):
        applied = error.records_applied
        _place_stage_responses(error.responses, positions[:applied], stage, results, general_errors)
        failed_may_have_applied: bool | None = error.failed_request_may_have_applied
    else:
        applied = 0
        failed_may_have_applied = False if failed_before_send else None
    failed_end = applied + TYPE_CURVE_BATCH_LIMIT
    for position in positions[applied:failed_end]:
        results[position] = _stage_failure_result(
            error, stage, f'[{position}]', may_have_applied=failed_may_have_applied
        )
    for position in positions[failed_end:]:
        results[position] = _not_sent_result(error, stage, f'[{position}]')


def _error_message(response: requests.Response | None) -> str:
    if response is None:
        return 'no response'
    try:
        payload = response.json()
    except ValueError:
        return response.text[:500]
    if isinstance(payload, dict):
        return str(payload.get('message') or payload)[:500]
    return str(payload)[:500]


def _unpaired_result(stage: str, location: str, result_count: int, record_count: int) -> Item:
    """The result of a record whose request was answered with a success status and an envelope whose `results`
    list differs in length from the request's records: no result can be paired with a record, so the record may
    have been written (`_batch.chunk_from_207_body` applies the same rule to a batched chunk)."""
    return {
        'status': 'Error',
        'code': 0,
        'errors': [
            {
                'name': f'{stage}UnpairedResults',
                'message': (
                    f'the server answered {result_count} results for {record_count} records, so the results could '
                    'not be paired with the records: the server may have applied this record'
                ),
                'location': location,
            }
        ],
        'mayHaveApplied': True,
    }


def _place_results(
    envelope: WriteResponse,
    positions: Sequence[int],
    stage: str,
    results: list[Item | None],
    general_errors: list[WriteError],
) -> None:
    """Put the results of one request's envelope back at the input positions of the records it carried. When the
    `results` list differs in length from `positions`, no result is placed: each record gets `_unpaired_result`
    (`mayHaveApplied` True), as `_batch.chunk_from_207_body` treats a chunk, since `results[i]` answers record `i`
    only when the lengths match. A live v2 envelope can lack `generalErrors`, hence `.get`."""
    envelope_results = envelope.get('results', [])
    if len(envelope_results) == len(positions):
        for position, result in zip(positions, envelope_results):
            results[position] = result
    else:
        for position in positions:
            results[position] = _unpaired_result(stage, f'[{position}]', len(envelope_results), len(positions))
    general_errors.extend(envelope.get('generalErrors', []))


class TypeCurvesV1Compatibility(TypeCurves):
    if TYPE_CHECKING:
        # Provided at runtime by `Forecasts`: the v1 representative-fit wrappers read forecast outputs, so
        # this class works only composed with `Forecasts` (as in `ComboCurveAPI`). Declared here for the
        # type checker only, with the same signature; mypy checks it against `Forecasts` there.
        def get_forecast_outputs(
            self, project_id: str, forecast_id: str, filters: QueryFilters | None = None
        ) -> ItemList: ...

    ###################################
    # Removed v1 reads, kept as wrappers
    ###################################

    def get_type_curve_daily_fits(self, project_id: str, type_curve_id: str) -> ItemList:
        """
        Deprecated: the v1 daily fit rows, read from `get_type_curve_volumes(..., 'daily')` and
        given back with `null` for each series v2 leaves out.

        https://docs.api.combocurve.com/api/get-v2-type-curve-volumes
        """
        warn_deprecated(_deprecation_message('get_type_curve_daily_fits', "get_type_curve_volumes(..., 'daily')"))
        return volumes_to_v1(self.get_type_curve_volumes(project_id, type_curve_id, 'daily'))

    def get_type_curve_monthly_fits(self, project_id: str, type_curve_id: str) -> ItemList:
        """
        Deprecated: the v1 monthly fit rows, read from `get_type_curve_volumes(..., 'monthly')`.

        https://docs.api.combocurve.com/api/get-v2-type-curve-volumes
        """
        warn_deprecated(_deprecation_message('get_type_curve_monthly_fits', "get_type_curve_volumes(..., 'monthly')"))
        return volumes_to_v1(self.get_type_curve_volumes(project_id, type_curve_id, 'monthly'))

    def _forecast_outputs_for_wells(self, project_id: str, forecast_id: str, well_ids: Sequence[str]) -> ItemList:
        """Forecast outputs for `well_ids`, read with `get_forecast_outputs` (repeated `well` keys, batches of
        100). No well ids, no request: an empty `well` filter would read every output of the forecast."""
        if not well_ids:
            return []
        return self.get_forecast_outputs(project_id, forecast_id, {'well': list(well_ids)})

    def get_type_curve_representative_fits(self, project_id: str, type_curve_id: str) -> ItemList:
        """
        Deprecated: v1 representative-well rows, built from `get_type_curve_wells` and the type
        curve forecast's outputs (one extra request per 100 wells). `rep` = not excluded and an
        output exists for the phase. `valid` and `hasData` have no v2 source and are left out.
        See `type_curve_conversions.representative_well_from_v2` for the formulas.

        https://docs.api.combocurve.com/api/get-v2-type-curve-wells
        """
        warn_deprecated(
            _deprecation_message('get_type_curve_representative_fits', 'get_type_curve_wells and forecast outputs')
        )
        type_curve = self.get_type_curve_by_id(project_id, type_curve_id)
        wells = self.get_type_curve_wells(project_id, type_curve_id)
        forecast_id = type_curve.get('forecast')
        outputs = (
            self._forecast_outputs_for_wells(project_id, str(forecast_id), [str(well['id']) for well in wells])
            if forecast_id
            else []
        )
        outputs_by_well_phase = {(str(output.get('well')), str(output.get('phase'))): output for output in outputs}
        forecast_series = str(type_curve.get('forecastSeries') or 'best')
        rows = [
            representative_well_from_v2(
                well,
                {
                    phase: outputs_by_well_phase[(str(well['id']), phase)]
                    for phase in PHASES
                    if (str(well['id']), phase) in outputs_by_well_phase
                },
                forecast_series,
            )
            for well in wells
        ]
        return self._keysort(rows, _REP_WELL_SORT_ORDER)

    ##########################
    # v1-shaped type-curve writes
    ##########################

    def post_type_curves(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates type curves through the v2 batch route. Records with v1 `fits` or `regressionType`
        are deprecated: the type curve is created first, then its fits are written with
        `put_type_curve_fits` (not atomic: a failed fits write leaves the type curve in place and
        reads as a failed result). v1 `normalizations` are not written.

        https://docs.api.combocurve.com/api/post-v2-type-curves-batch
        """
        if not any(_has_v1_type_curve_fields(record) for record in data):
            return super().post_type_curves(project_id, data)
        warn_deprecated(
            _deprecation_message('post_type_curves', 'post_type_curves without fits, then put_type_curve_fits')
        )
        return self._write_v1_type_curves(project_id, data, replace_by_name=False)

    def put_type_curves(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Deprecated: v1 upsert by name. Names that exist are merged with `patch_type_curves` (v2
        merges where v1 replaced: a stored field the record leaves out stays); the rest are created.
        v1 `fits` are then written with `put_type_curve_fits`; v1 `normalizations` are not written.
        An empty `data` raises `ValueError` before any request.

        https://docs.api.combocurve.com/api/patch-v2-type-curves-batch
        """
        warn_deprecated(_deprecation_message('put_type_curves', 'patch_type_curves / post_type_curves'))
        return self._write_v1_type_curves(project_id, data, replace_by_name=True)

    def _write_v1_stage(
        self,
        method: str,
        url: str,
        stage: str,
        positions: Sequence[int],
        bodies: ItemList,
        results: list[Item | None],
        general_errors: list[WriteError],
    ) -> None:
        """Send one stage (the creates as a POST, the updates as a PATCH, to the v2 batch route, in requests of
        `TYPE_CURVE_BATCH_LIMIT`, as `TypeCurves.post_type_curves` / `patch_type_curves` send them) and place each
        record's answer at its input position. The responses are read here, after the requests, rather than by
        `_post_items`: that parse raises at a body that is not JSON, which stopped the later requests and lost
        the answers already received. A failure of a request is placed by `_place_stage_failure`; every
        `Exception` is caught (a `PartialWriteError` of whatever type it wraps, a `requests` error, a refused token,
        any other error), so a failed stage never loses the results of the stages before it.
        `KeyboardInterrupt` and `SystemExit` are not caught. The headers are fetched through a
        `_transport._HeaderFetch`, so an error of the auth-header fetch on the stage's first request reads as not
        sent (`mayHaveApplied` False)."""
        responses: list[requests.Response] = []
        header_fetch = _HeaderFetch(self._auth_headers)
        try:
            for response in self._request_items_pages_chunks(
                method,
                url,
                [bodies[position] for position in positions],
                chunksize=TYPE_CURVE_BATCH_LIMIT,
                header_fetch=header_fetch,
            ):
                responses.append(response)
        except Exception as error:
            _place_stage_failure(
                error, stage, positions, results, general_errors, failed_before_send=header_fetch.failed
            )
        else:
            _place_stage_responses(responses, positions, stage, results, general_errors)

    def _write_v1_type_curves(self, project_id: str, data: ItemList, replace_by_name: bool) -> list[WriteResponse]:
        """The v1 write: an empty `data` is refused before any request (`put_type_curves` read the type curves
        first). A split create or patch that fails on a later request keeps the earlier results
        (`_place_stage_failure`)."""
        self._require_records(data, 'type curve')
        fits_bodies = [fits_from_v1(record) if 'fits' in record else None for record in data]
        bodies: ItemList = [
            {field: copy.deepcopy(value) for field, value in record.items() if field not in _V1_TYPE_CURVE_ONLY_FIELDS}
            for record in data
        ]
        update_positions: list[int] = []
        if replace_by_name:
            existing_ids = {
                str(type_curve.get('name')): str(type_curve.get('id'))
                for type_curve in self.get_type_curves(project_id)
            }
            for position, body in enumerate(bodies):
                existing_id = existing_ids.get(str(body.get('name')))
                if existing_id is not None:
                    body['id'] = existing_id
                    update_positions.append(position)
        create_positions = [position for position in range(len(bodies)) if position not in update_positions]

        results: list[Item | None] = [None] * len(bodies)
        general_errors: list[WriteError] = []
        url = self.get_type_curves_batch_url(project_id)
        for method, stage, positions in (('post', 'Create', create_positions), ('patch', 'Patch', update_positions)):
            if positions:
                self._write_v1_stage(method, url, stage, positions, bodies, results, general_errors)

        # A guard: every stage places a result at each of its positions (an envelope of the wrong length gives
        # `_unpaired_result`), so no record is left without one; were one left, it is reported, not dropped.
        for position, result in enumerate(results):
            if result is None:
                results[position] = {
                    'status': 'Error',
                    'code': 0,
                    'errors': [
                        {
                            'name': 'MissingResult',
                            'message': 'the server returned no result for this record',
                            'location': f'[{position}]',
                        }
                    ],
                }

        for position, fits in enumerate(fits_bodies):
            result = results[position]
            if fits is None or result is None or not _is_success_code(result.get('code')):
                continue
            type_curve_id = str(result.get('id') or bodies[position].get('id'))
            try:
                self.put_type_curve_fits(project_id, type_curve_id, fits)
            except requests.RequestException as error:
                failure = _stage_failure_result(error, 'FitsWrite', f'[{position}].fits')
                failure['id'] = type_curve_id
                results[position] = failure

        present = [result for result in results if result is not None]
        failed_count = sum(1 for result in present if not _is_success_code(result.get('code')))
        return [
            WriteResponse(
                successCount=len(present) - failed_count,
                failedCount=failed_count,
                results=present,
                generalErrors=general_errors,
            )
        ]

    ##############################
    # v1-shaped lookup-table input
    ##############################

    def _lookup_tables_in_v2_form(self, method_name: str, tables: Sequence[Item]) -> ItemList:
        if not any(lookup_table_uses_v1_fields(table) for table in tables):
            return list(tables)
        warn_deprecated(
            _deprecation_message(
                method_name,
                'the v2 rule fields (riskFactorPeak*, normalization); v2 rules apply to every phase, '
                'so a v1 rule written for one phase now applies to all phases',
            )
        )
        return [lookup_table_from_v1(table) if lookup_table_uses_v1_fields(table) else table for table in tables]

    # Provenance: the swapped halves were seen on 2 of 2 migrated tables on 2026-11-05.
    def _with_v1_lookup_table_id(
        self, method_name: str, lookup_table_id: str, call: Callable[[str], _ResultType]
    ) -> _ResultType:
        """Call with `lookup_table_id`; on a `LookupTableNotFoundError` 404, call once more with the
        id CC gave the migrated v1 table (halves swapped, seen on 2 of 2 tables) and warn. A
        second 404 raises."""
        try:
            return call(lookup_table_id)
        except requests.HTTPError as error:
            if not _is_lookup_table_not_found(error):
                raise
            try:
                swapped_id = lookup_table_id_from_v1(lookup_table_id)
            except ValueError:
                raise error from None
            result = call(swapped_id)
            warn_deprecated(_deprecation_message(method_name, f'the v2 lookup-table id {swapped_id}'))
            return result

    def post_type_curve_lookup_table(self, project_id: str, data: Item) -> Item:
        """
        Creates one type-curve lookup table; v1 rule fields are translated (deprecated).

        https://docs.api.combocurve.com/api/post-v2-type-curve-lookup-table
        """
        table = self._lookup_tables_in_v2_form('post_type_curve_lookup_table', [data])[0]
        return super().post_type_curve_lookup_table(project_id, table)

    def post_type_curve_lookup_tables(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates type-curve lookup tables; v1 rule fields are translated (deprecated).

        https://docs.api.combocurve.com/api/post-v2-type-curve-lookup-tables-batch
        """
        tables = self._lookup_tables_in_v2_form('post_type_curve_lookup_tables', data)
        return super().post_type_curve_lookup_tables(project_id, tables)

    def put_type_curve_lookup_tables(self, project_id: str, data: ItemList) -> list[WriteResponse]:
        """
        Creates or replaces type-curve lookup tables by name; v1 rule fields are translated
        (deprecated).

        https://docs.api.combocurve.com/api/put-v2-type-curve-lookup-tables-batch
        """
        tables = self._lookup_tables_in_v2_form('put_type_curve_lookup_tables', data)
        return super().put_type_curve_lookup_tables(project_id, tables)

    def get_type_curve_lookup_table_by_id(self, project_id: str, lookup_table_id: str) -> Item:
        """
        Returns one type-curve lookup table. A v1 id falls back to the migrated table's id
        (deprecated).

        https://docs.api.combocurve.com/api/get-v2-type-curve-lookup-table-by-id
        """
        return self._with_v1_lookup_table_id(
            'get_type_curve_lookup_table_by_id with a v1 lookup-table id',
            lookup_table_id,
            lambda table_id: super(TypeCurvesV1Compatibility, self).get_type_curve_lookup_table_by_id(
                project_id, table_id
            ),
        )

    def put_type_curve_lookup_table_by_id(self, project_id: str, lookup_table_id: str, data: Item) -> Item:
        """
        Replaces one type-curve lookup table. v1 rule fields are translated and a v1 id falls back
        to the migrated table's id (both deprecated).

        https://docs.api.combocurve.com/api/put-v2-type-curve-lookup-table-by-id
        """
        table = self._lookup_tables_in_v2_form('put_type_curve_lookup_table_by_id', [data])[0]
        return self._with_v1_lookup_table_id(
            'put_type_curve_lookup_table_by_id with a v1 lookup-table id',
            lookup_table_id,
            lambda table_id: super(TypeCurvesV1Compatibility, self).put_type_curve_lookup_table_by_id(
                project_id, table_id, table
            ),
        )

    # Provenance: v2 not resolving a migrated table's swapped v2 id (its v1 id) was seen live 2026-11-05.
    def delete_type_curve_lookup_table_by_id(self, project_id: str, lookup_table_id: str) -> CaseInsensitiveDict[str]:
        """
        Deletes one type-curve lookup table. When nothing matched (`X-Delete-Count: 0`, or a 404
        `LookupTableNotFoundError`) and the id is a v1 id, the migrated table's id is tried once
        (deprecated).

        A migrated table's swapped v2 id is its v1 id, which v2 does not resolve,
        and swapping a v2 id that was never a v1 id gives an id with random bytes where the
        timestamp belongs; either way the retry cannot delete another live table except by an
        ObjectId collision.

        https://docs.api.combocurve.com/api/delete-v2-type-curve-lookup-table-by-id
        """
        headers: CaseInsensitiveDict[str] | None = None
        not_found_error: requests.HTTPError | None = None
        try:
            headers = super().delete_type_curve_lookup_table_by_id(project_id, lookup_table_id)
        except requests.HTTPError as error:
            if not _is_lookup_table_not_found(error):
                raise
            not_found_error = error
        if headers is not None and headers.get('X-Delete-Count') != '0':
            return headers
        try:
            swapped_id = lookup_table_id_from_v1(lookup_table_id)
        except ValueError:
            if headers is None and not_found_error is not None:
                raise not_found_error from None
            assert headers is not None
            return headers
        swapped_headers = super().delete_type_curve_lookup_table_by_id(project_id, swapped_id)
        if swapped_headers.get('X-Delete-Count') not in (None, '0'):
            warn_deprecated(
                _deprecation_message(
                    'delete_type_curve_lookup_table_by_id with a v1 lookup-table id',
                    f'the v2 lookup-table id {swapped_id}',
                )
            )
        return swapped_headers
