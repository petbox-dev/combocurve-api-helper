import datetime
from decimal import Decimal
from typing import Any, Literal, Optional, Union

# Scope of a non-`unique` econ model: the endpoint family it was read from (see `model_type`).
ModelScope = Literal['project', 'company']


def model_type(unique: bool, scope: ModelScope = 'project') -> str:
    """CSV 'Model Type' value for a model.

    A `unique` model (one written inline on a single well/assignment) is always
    'unique'. Otherwise the value is the model's SCOPE -- 'project' for a project
    econ model, 'company' for one fetched from a company endpoint. The API dict
    carries no scope field, so the caller supplies it via `Context.scope`; the
    default keeps the historical 'project' behaviour for callers that pass none.
    """
    if unique:
        return 'unique'
    return scope


def _parse_iso(value: str) -> datetime.datetime:
    v = value.replace('Z', '+00:00') if value.endswith('Z') else value
    return datetime.datetime.fromisoformat(v)


def to_csv_date(iso: Optional[str]) -> str:
    if not iso:
        return ''
    return _parse_iso(iso).strftime('%m/%d/%Y')


def to_csv_datetime(iso: Optional[str]) -> str:
    if not iso:
        return ''
    return _parse_iso(iso).strftime('%m/%d/%Y %H:%M:%S')


def from_csv_date(s: str) -> str:
    if not s:
        return ''
    return datetime.datetime.strptime(s, '%m/%d/%Y').date().isoformat()


# Provenance: real CC exports have been observed to carry both spellings in the same column (CAPEX escalation-start
# dates).
def from_csv_date_flexible(s: str) -> str:
    """Parse a date cell that may be CC's canonical `MM/DD/YYYY` OR ISO `YYYY-MM-DD` to an
    ISO date string; '' for an empty or whitespace-only cell.

    A LIBERAL reader (`from_csv_date` is the strict `MM/DD/YYYY`-only one). Real CC exports
    can carry BOTH spellings in the same column -- e.g. CAPEX
    escalation-start dates -- so a round-trip reader must not raise on either. The WRITE
    side stays canonical `MM/DD/YYYY` (`to_csv_date`); only reads are liberal.
    """
    text = s.strip()
    if not text:  # empty OR whitespace-only -- checked after strip so '   ' is not parsed
        return ''
    try:
        return datetime.datetime.strptime(text, '%m/%d/%Y').date().isoformat()
    except ValueError:
        return _parse_iso(text).date().isoformat()


# String spellings a parquet-read null can take when the caller has not normalized it (a
# pandas NaT/NaN or a bare None stringified). Treated as blank by the forecast converters
# and by `to_csv_iso_date` below; single-sourced here so the "what is a null text" rule has
# one home as more export converters are added.
NULL_TEXTS = frozenset({'', 'nan', 'NaT', 'None'})


# Provenance: the ISO dates of the forecast-parameters export surface were verified against a real CC 'Forecast
# Parameters' UI export.
def to_csv_iso_date(value: Any) -> str:
    """Format a forecast-export date as ISO `YYYY-MM-DD`, or '' for a null.

    The forecast-parameters export surface writes ISO dates, UNLIKE the econ-model
    surface's `MM/DD/YYYY` (`to_csv_date` above). Accepts a `datetime.date`/`datetime.datetime`,
    an ISO-8601
    string, or a null: `None`, `''`, or a value whose `str()` is 'NaT'/'nan'/'None' (the
    shapes a parquet-read null takes when the caller has not normalized it).
    """
    if value is None:
        return ''
    # `datetime` is a subclass of `date`, so test it first and drop the time part.
    if isinstance(value, datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    text = str(value).strip()
    if text in NULL_TEXTS:
        return ''
    return _parse_iso(text).date().isoformat()


def yes_blank(b: Optional[bool]) -> str:
    return 'yes' if b else ''


def yes_no(b: Optional[bool]) -> str:
    return 'yes' if b else 'no'


def parse_yes_blank(s: str) -> bool:
    return s.strip().lower() == 'yes'


def parse_yes_no(s: str) -> bool:
    return s.strip().lower() == 'yes'


def _float_str(f: float) -> str:
    """Shortest round-trippable decimal string for `f`, never in exponent form.

    Python's `str`/`repr` switch to scientific notation for |f| < 1e-4 (e.g.
    `str(5e-05) == '5e-05'`) and for very large magnitudes -- which does not match
    CC's decimal CSV cells and breaks the forward + round-trip contract. `repr`
    still gives the shortest string that round-trips to `f`; when that is in
    exponent form, `Decimal` re-expands it positionally without losing precision.
    """
    s = repr(f)
    if 'e' in s or 'E' in s:
        s = format(Decimal(s), 'f')
    return s


def num_to_csv(value: Any) -> str:
    if isinstance(value, int):
        return str(value)
    f = float(value)
    if f == int(f):
        return str(int(f))
    return _float_str(f)


def num_to_csv_float(value: Any) -> str:
    """Like num_to_csv, but always renders with a decimal point ('100' -> '100.0').

    Used for every column a mapper lists in `float_columns`. CC's own export writes a number
    in the form CC stores it ('9' for an integer, '9.0' for a double), and the API's JSON drops
    the '.0', so that form cannot be recovered from API data; a float-valued column is
    therefore always written in float form.
    """
    s = _float_str(float(value))
    if '.' not in s:
        s += '.0'
    return s


def csv_to_num(s: str) -> Union[int, float]:
    """An integer-valued cell (offset, period, count): '12' -> 12, '12.0' -> 12."""
    f = float(s)
    if f == int(f):
        return int(f)
    return f


def csv_to_float(s: str) -> float:
    """A cell of a `float_columns` column: always a float ('9' -> 9.0)."""
    return float(s)


# CC's `entireWellLife` field is the "flat criteria" marker. Both 'Flat' and the
# equivalent 'Entire Well Life' (carried by some Pricing models) denote the same flat
# criteria. We do not control CC's vocabulary, so any value outside this known set must
# fail loud rather than be silently mapped to 'flat' -- an unrecognized marker then
# surfaces (to be handled) instead of corrupting the mapping.
ENTIRE_WELL_LIFE_VALUES = frozenset({'Flat', 'Entire Well Life'})

# The literal `entireWellLife` value this package writes back on the inverse (CSV -> API)
# pass for a 'flat' criteria row -- 'Flat' is one of the two values `ENTIRE_WELL_LIFE_VALUES`
# accepts on read, and is the value used for write-back.
ENTIRE_WELL_LIFE_MARKER = 'Flat'


def check_entire_well_life(value: str) -> None:
    """Validate a CC `entireWellLife` flat-criteria marker; raise on any unknown value."""
    if value not in ENTIRE_WELL_LIFE_VALUES:
        raise NotImplementedError(f'Unknown entireWellLife value: {value!r}')


def flat_or_dates_criteria(entire_well_life: Optional[str], dates: Optional[str], *, what: str) -> tuple[str, str]:
    """Shared 'flat'/'dates' (Criteria, Period) CSV pair for a pydantic row that carries
    exactly one of `entireWellLife`/`dates` (StreamProperties/Differentials/Pricing rows
    all share this exact shape). Validates `entire_well_life` via `check_entire_well_life`
    when present; raises `NotImplementedError` when neither field is set. `what` names the
    caller's row kind, for a legible error message only.
    """
    if entire_well_life is not None:
        check_entire_well_life(entire_well_life)
        return 'flat', ''
    if dates is not None:
        return 'dates', to_csv_date(dates)
    raise NotImplementedError(f'Unknown {what} criteria row: entireWellLife/dates both None')


def flat_or_dates_row_kwargs(criteria_csv: str, period_csv: str, marker: str) -> dict[str, Any]:
    """Inverse of `flat_or_dates_criteria`: build the `{'entire_well_life': ...}` or
    `{'dates': ...}` row kwarg for a CSV 'Criteria'/'Period' cell pair. `marker` is the
    write-back `entire_well_life` value to use for a 'flat' row (see
    `ENTIRE_WELL_LIFE_MARKER`). Raises `NotImplementedError` on any other Criteria value --
    unlike the pre-refactor Differentials inverse, an unknown Criteria is never silently
    treated as 'dates'.
    """
    if criteria_csv == 'flat':
        return {'entire_well_life': marker}
    if criteria_csv == 'dates':
        return {'dates': from_csv_date(period_csv)}
    raise NotImplementedError(f'Unknown Criteria: {criteria_csv!r}')


# API model-name value <-> CSV display for 'Escalation' (and, in Capex, 'Depreciation')
# columns. ProductionTaxes and Capex render the API 'none' model as the title-cased
# string 'None' -- NOT lowercase 'none'. Differentials and Expenses CSVs, by contrast,
# render 'none' unchanged (lowercase) -- pass `title=False` for those. Any other model
# name passes through unchanged in both modes. Python `None` (the field simply absent/
# unset) always inverts with '' regardless of `title`.
_API_NONE_MODEL = 'none'
_CSV_NONE_MODEL = 'None'


def escalation_to_csv(value: Optional[str], *, title: bool) -> str:
    if value is None:
        return ''
    if title and value == _API_NONE_MODEL:
        return _CSV_NONE_MODEL
    return value


def escalation_from_csv(s: str, *, title: bool) -> Optional[str]:
    if not s:
        return None
    if title and s == _CSV_NONE_MODEL:
        return _API_NONE_MODEL
    return s


# Underscore/space enum-token conversion for columns like ProductionTaxes' 'Rate Type'
# ('gross_well_head' <-> 'gross well head') and 'Rate Rows Calculation Method'
# ('non_monotonic' <-> 'non monotonic'). `None`/'' inverts to '' /`None` like every
# other optional-string column.
def enum_to_csv(v: Optional[str]) -> str:
    if v is None:
        return ''
    return v.replace('_', ' ')


def enum_from_csv(s: str) -> Optional[str]:
    if not s:
        return None
    return s.replace(' ', '_')


# API phase (camelCase, e.g. `dripCondensate`) -> CSV display value. Shared table used by
# the Differentials and Pricing mappers -- both mappers' phase set is exactly
# {oil, gas, ngl, dripCondensate}. NOT shared with ProductionTaxes/Expenses, which key
# drip cond as the snake_case `drip_condensate` (a real API difference, not an oversight),
# nor with StreamProperties, whose phase map is embedded in a larger category table.
PHASE_TO_CSV_CAMEL: dict[str, str] = {'oil': 'oil', 'gas': 'gas', 'ngl': 'ngl', 'dripCondensate': 'drip cond'}
