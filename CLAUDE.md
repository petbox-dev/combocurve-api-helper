# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`combocurve-api-helper` is a typed Python client library that maps ComboCurve's v1 REST API
(`https://api.combocurve.com/v1`) to Python methods. It is published to PyPI; consumers `pip install`
it and drive it through the single `ComboCurveAPI` class. There is no application or service here —
just the library and its type/lint/test tooling.

## CRITICAL: this is a PUBLIC repo — no confidential data

This repository is public. NEVER commit confidential client/project data. This applies
especially to the econ-model test fixtures (`econ_models/fixtures/*.csv`) and to any
"verified live" provenance comments or test dicts:

- **Project names** and **model names** — including well/unit names and ARIES lookup keys —
  must be anonymized to synthetic placeholders (`Sample Project A`, `Sample Well 1`,
  `SAMPLE_*_LOOKUP`, …). Real live model **ObjectIds** likewise (they are not load-bearing —
  any 24-hex value works).
- Before committing a new fixture or a "verified live, project X, model Y" comment, replace
  the specifics with synthetic values. Afterward, grep the tree to confirm no real
  project/model/well names remain (mind line-wrapped names in comments).
- Bare basin/state geology words are fine once the client/project linkage is removed.

## CRITICAL: econ-model names differ by API surface

`assets/econModels.json` exists for exactly one reason: **an econ model is named
DIFFERENTLY on different API surfaces, and the forms do NOT reliably match.**
Each entry maps the forms for one model. When you touch econ-model / assignment /
qualifier / combo code, resolve the correct form from `econModels.json` for the
specific surface — never assume one form works everywhere.

| API surface | Form (`econModels.json` field) | Example |
|---|---|---|
| Scenario `/qualifiers` `econModel`, combo `qualifiers[].assumption`, `assignments/econ-models` grid `model` key | **camelCase** (`qualifier`) | `ownershipReversion`, `fluidModel` |
| Type filter (`get_econ_models_by_type`) | **PascalCase** (`econModelType`) | `OwnershipReversion`, `FluidModel` |
| Econ-model CRUD route **and assignment route `{econName}`** | **kebab** (`route`) | `ownership-reversions`, `fluid-models` |

**The assignment route's `{econName}` is the kebab `route`, NOT the PascalCase
`econModelType`.** The server tolerates PascalCase for most types by coincidental
normalization, but REJECTS it for `FluidModel` (`InvalidEconName: fluidmodel`) —
only the kebab `route` resolves, for all 16 assignable types (verified live; the
data dictionary's "Econ Model Assignment" example also uses the kebab form).
`APIBase._econ_model_route` (the one econModelType -> path-segment lookup, used by the project CRUD, company
CRUD and assignment url builders alike) therefore returns `route`.

Single-word models (`capex`, `pricing`) collapse all three forms to one lowercase
string and HIDE the distinction — that is the trap that hides bugs. **`FluidModel`
is the canary: test the multi-word / FluidModel case whenever you touch
assignment/qualifier code.** Diagnosis: a bad `econName` → `InvalidEconName`; a
valid `econName` with a nonexistent id → `EconTypeMismatch` — use that to tell a
name error from an id error.

(Related but separate: **forecast documents** are NOT assignable via the
assignment route — it returns `EconTypeMismatch: not 'forecast'`. Forecast→
qualifier wiring is a CC-UI operation; the grid is read-only.)

## TODOs

Outstanding work is in `docs/todo/`. Read `docs/todo/README.md` before you add an item. Adding an
item includes its row in the README index. Never write `# TODO:` in code.

## Commands

Run from the repo root:

```bash
make install                                  # pip install -e . --group dev (editable, dev dependency group)
mypy src tests scripts                        # type check (primary gate)
ruff check src tests scripts                  # lint (rules in pyproject.toml [tool.ruff.lint])
ruff format --check src tests scripts         # format check (line-length 120, single quotes; drop --check to apply)
pytest                                        # tests (testpaths = tests)
pytest tests/test_keysort.py::test_reverse_flips_the_order   # single test
CC_LIVE_TEST=1 pytest tests/test_api.py       # live read-only tests (needs ~/.combocurve/dev creds and .env)
```

`make test` and `scripts/test.sh` / `scripts/test.ps1` / `scripts/test.bat` are the canonical
pre-commit checks -- all four run ruff (`check` + `format --check`), mypy, then pytest (`make lint` is
the same without pytest). The README contributing flow documents `make test`; it must pass before
committing. The Makefile uses POSIX commands, so on Windows it runs from Git Bash or WSL, not PowerShell.

`make build` cleans `build/`, `dist/` and the egg-info, then runs `python -m build`. `make publish` runs
`make test`, `make build`, then `twine upload dist/*` -- it uploads to PyPI, so never run it unless the
user asks.

**`scripts/` is in the gate on purpose.** It holds the codegen and audit tools, and their *string
literals* emit source that lands in `src/` -- a stale annotation there ships code that cannot run.
This is not hypothetical: `audit_econ_model_drift.py` printed a `_BASELINE_KEYS: Dict[str, ...]`
literal for pasting into `drift.py`, which imports no `Dict` and has no `from __future__ import
annotations`, so pasting raised `NameError`. A repo-wide typing sweep rewrote every real annotation
in that file but could not see inside the string. Keep `scripts/` in all four runners (the Makefile `lint` target and the three `scripts/test.*`).

`mypy` is `strict = true` in `pyproject.toml`, plus `warn_unreachable`, `warn_no_return`, and
`disallow_any_unimported`. Every function needs full parameter and return annotations. Note
`warn_unreachable` makes defensive `isinstance` guards on typed parameters an error -- the two in
`base.extract_id` / `base.index_of` carry `# type: ignore[unreachable]` and a comment saying they are
runtime guards for untyped callers; keep that form rather than deleting the guard.

`ruff` lints `E/W/F/I/UP/B/SIM/TC/RUF` + `C90` (`SIM108` ignored: at line-length 120 it argues for
115-character ternaries that read worse than the if/else they replace).

## Python floor is 3.9.13 — annotation style follows from it

`requires-python = '>=3.9.13'`. The patch level came from `combocurve-api-v1`, which declared
`>=3.9.13` from its 0.2.5. 2.5.0 removed that dependency, so nothing now needs the patch level; it was
kept so that release did not change the install floor.

What that permits, and what it does not:

- **PEP 585 builtin generics (`dict[str, X]`, `list[X]`) — always fine.** Valid at runtime on 3.9.
  Prefer them; ruff `UP006` enforces it. Import `Sequence`/`Mapping`/`Iterator`/`Callable` from
  `collections.abc`, not `typing` (`UP035`).
- **PEP 604 unions (`X | None`) — only where the annotation is never evaluated**, i.e. in a module
  with `from __future__ import annotations`, or inside a quoted annotation. `X | Y` is 3.10+ at
  runtime. Ruff is target-aware and will not offer the rewrite otherwise, so trust it.
- **Runtime-evaluated positions must keep `Optional` / `Union`**: `TypeAlias` right-hand sides (e.g.
  `JsonValue` in `base.py`), unquoted `cast()` first arguments, and every annotation in a module that
  lacks the future import. The **pydantic econ-model row models keep `Optional` / `Union`** for this
  reason — pydantic re-evaluates string annotations at runtime, so `X | None` breaks there on 3.9 even
  *with* the future import. Match each module's existing spelling, including in prose/docstrings.
- `typing_extensions` is a real dependency: `TypeAlias` is 3.10+ and `Self` is 3.11+.

A `TYPE_CHECKING` block requires `from __future__ import annotations` in the same module, or the
deferred import raises `NameError` when the annotation is evaluated.

## Credentials, and the import-time read (gotcha)

ComboCurve issues two credential types. Both come as a ZIP from the company "API & Sync" page, with
the files in a `combocurve/` folder:

| Type | Credential file | Token | Extra header |
|---|---|---|---|
| OAuth client credentials (v2, current) | `api-credentials.json` (`type: combocurve_oauth2_client`) | POST to `https://api.combocurve.com/v1/oauth/token`, 1 hour | `x-backend-version: v2` on **every** request |
| Service account (v1, legacy; no longer issued) | `api-service-account-key.json` (`type: service_account`) | RS256 JWT signed locally | none |

Both carry `api-key.txt`, sent as `x-api-key`. **Each download has its own key, and a key works only
with its own credential** (verified 2026-10-27: the service account with the OAuth key answers 403
`API api.combocurve.com is invalid for the consumer project`; the same 403 comes from an OAuth token
without `x-backend-version`). The shipped `api-credentials.json` spells the ids `client_id` /
`client_secret`, while the docs page shows `clientId` / `clientSecret`; `OAuthClientCredentials` reads
both. The token request body uses the camelCase names (verified live).

**The OAuth backend's `Link` header points at its internal Cloud Run host**
(`external-api-<n>.us-central1.run.app`), not `api.combocurve.com`. Following it answers 401 and sends
the credentials to that host. `_next_page_url_on_request_origin` keeps the request's scheme and host
and takes only the path and query from `Link`. Never follow a `Link` url as given. `auth.py` implements both (`OAuthClientAuth`,
`ServiceAccountAuth`); there is no dependency on `combocurve-api-v1` since 2.5.0. Both cache the
token and replace it 60 s before expiry (or at half its lifetime, if shorter). **Do not fetch an OAuth
token per request**: the token endpoint allows 10 requests per `clientId` per 15 minutes. The expiry
is wall-clock time so that a pickled client keeps a valid token in another process. `OAuthClientAuth`
also keeps its token on disk (`config.TOKEN_CACHE_DIRECTORY`, `~/.combocurve/token-cache/`, one file
per token URI + client id + secret; `cache_token_on_disk=False` turns it off), so a new script run
reuses it, and it reads the file again before each fetch. The file stores `written_at` and
`refresh_at`; a file written more than 5 s in the future, or with a refresh before its write or
more than 24 h after it, is refused, because the file is rewritten only after a fetch and a bad `refresh_at` would otherwise keep
a dead token in use on every run. `tests/conftest.py` points that directory
at a fresh temp directory for every test (autouse); a test must not touch the real one. A refused token
raises `ComboCurveAuthError`, which is deliberately not a `requests.RequestException` so that
`_send_request` does not send it again.

Where the credentials come from:

- `ComboCurveAPI.from_credentials_directory(path)` reads an unzipped download: `api-key.txt` with one
  credential file, at the top of `path` or in its `combocurve/` folder. If both credential files are
  present it uses OAuth with a `DeprecationWarning`; that becomes an error in a 3.x release, not before 2027-01-31.
- `ComboCurveAPI()` does the same with `~/.combocurve`, and falls back to the older layout
  (`combocurve.json` + `cc-api.config.json` `{"apikey": ...}`) with a `DeprecationWarning`. The
  older `combocurve.json` may hold either type; its `type` field selects the auth (no `type` means
  service account, because `combocurve-api-v1` never read it).
- `ComboCurveAPI.from_alternate_config(...)` reads the older layout; deprecated, removed in a 3.x release, not before 2027-01-31.
- `ComboCurveAPI(auth=...)` takes any object with `get_auth_headers()`.

`_deprecation.warn_deprecated` attributes each warning to the first caller outside the package, because
the call depth differs per entry point and Python shows a `DeprecationWarning` only for `__main__`.

**Importing the package still needs an API key in `~/.combocurve/`**: `config.cfg` is loaded at module
load, from `api-key.txt` (native layout, preferred) or `cc-api.config.json`. That read is removed in
a 3.x release, not before 2027-01-31. Example files are in `config-examples/`.
`test_api.py` and `test_assignments_live.py` exercise the live API using dev creds under
`~/.combocurve/dev/`, an unzipped credential download read with `from_credentials_directory`; both
skip unless `CC_LIVE_TEST=1` and `find_native_credentials_directory` finds `api-key.txt` there, so they
do not run in CI or on machines without dev access. The skip predicate uses the same lookup as the
loader on purpose: a hand-written filename that does not match makes the predicate always true and the
live tests silently un-runnable, which is what happened to `test_api.py` (it looked for
`cc_api_config.json`) until 2.1.0. `test_api.py` is read-only;
**`test_assignments_live.py` performs writes** (it creates and deletes throwaway `APIHF <8 hex>`
scenario qualifiers (at most 16 characters since 48.1, so they do not carry the fixture prefix), a saved combo and a scenario lookup table, and assigns/unassigns the dates model on two wells).
`test_embedded_lookup_tables_live.py` also performs writes on dev (it creates and deletes a throwaway
`API Helper Fixture ELT *` embedded lookup table at project and company scope; needs `CC_DEV_PROJECT_ID`).
The dev target ids are environment variables with **no defaults**, because a real id must not sit in
this public repo: `CC_DEV_PROJECT_ID` (the one `test_api.py` test that needs it skips without it), and
`CC_DEV_PROJECT_ID`, `CC_DEV_SCENARIO_ID`, `CC_DEV_DATES_MODEL_ID` (`test_assignments_live.py` skips
unless all three are set). `test_type_curves_v2_live.py` performs writes (it creates and deletes its own
type curve and lookup table in `CC_DEV_PROJECT_ID`) and also needs `CC_DEV_TYPE_CURVE_ID`, a type curve of
that project with fits on every phase, a normalization and at least 10 wells, which it only reads. It ran on
production until 2026-11-21, because the dev tenant was not enrolled in Type Curve 2.0; dev answers the v2
routes since (checked 2026-11-22), so no test writes to production any more. `test_econ_settings_live.py`, `test_formations_live.py`,
`test_shapefiles_live.py` and `test_production_comments_live.py` also write `API Helper Fixture*` objects on
dev and delete them; the econ-settings test also needs `CC_DEV_ECON_CATEGORY` and `CC_DEV_ECON_COLUMN_KEY`
(a real econ column and its category, e.g. `Cash Flow` / `net_income`). `test_well_calcs_live.py` starts a
well-calcs run on the first company well and the first project well of dev (`take=1`), which refreshes the
calculated headers of those existing wells; it creates nothing (the project test needs `CC_DEV_PROJECT_ID`).
`test_general_options_live.py` creates and deletes a throwaway general-options model, assigns it to the dev
scenario, unassigns it and puts the scenario's own model back (needs `CC_DEV_PROJECT_ID` and `CC_DEV_SCENARIO_ID`).
Production comments are enabled on
dev since 2026-11-22 (they answered `ProductionCommentsDisabledError` before); the company-scope comment needs a
company well, not a project well. The dev credentials
path and the fixture prefix live in `tests/live_support.py`; the session-scoped `dev_api` fixture in
`tests/conftest.py` builds one client per run, so a run fetches at most one dev token. Put these variables in a repo-root `.env` (gitignored; copy `.env.example`):
`tests/conftest.py` loads it with `python-dotenv` (a `dev` dependency-group entry), searching upward
from `tests/`, so the working directory does not matter. A variable already set in the shell wins.

## Architecture

**Single entrypoint via mixin composition.** `ComboCurveAPI` (`__init__.py`) is an empty class that
multiply-inherits every endpoint group: `Root, Projects, Scenarios, Production, EconRuns, Wells, Models,
CompanyModels, Forecasts, TypeCurvesV1Compatibility (over TypeCurves), Directional, ForecastConfigurations,
OwnershipQualifiers, Exports, EmbeddedLookupTables, EconSettings, ProductionComments, Formations, Shapefiles,
WellCalcs, ProposedWells, InventoryPlans, InventoryScenarios` (the last four are the 48.1 groups; the dev tenant
answered 404 to every inventory route on 2026-12-08; production answered the list and count calls with 200 but
held no inventory objects, so beyond those calls the three inventory mixins are not verified live). Each of those is a mixin in its own module that
subclasses `APIBase`. Users only ever instantiate `ComboCurveAPI`. `GeneralOptionsAssignments` (listed before
`Models`, which it subclasses) is the one scenario-level assignment: a scenario holds one general-options model,
with no wells and no qualifier, so it is outside the per-well assignment methods and the econ-model grid
(`econModels.json` keeps `assignable: false` for it on purpose; the flag only gates per-well methods). It also
overrides the generated `post_general_options_models` to document a server quirk: a model read back has 15
discount rows and the write demands 16 (dev 2026-12-09).

**`base.py` is the HTTP engine.** `APIBase` holds the auth object and all request plumbing. For each verb
there are four parallel methods following one naming scheme:

- `_<verb>_responses_iterator` → yields raw `requests.Response` per page
- `_<verb>_responses` → list of `Response`
- `_<verb>_items_iterator` → yields `ItemList` (JSON parsed to list-of-dicts) per page
- `_<verb>_items` → flattened `ItemList`

GET goes through `_request_items_pages` (a wrapper over `_request_pages_with_next_url`, which `iter_pages` also
calls); POST/PATCH/PUT/DELETE go through `_request_items_pages_chunks`,
which splits `data` into `chunksize` batches (via `more_itertools.chunked`) sent in order. When a later request
fails after earlier ones were answered, the error raised is a `PartialWriteError` (`_partial_write.py`, exported)
made as a subclass of the exception actually raised (an `HTTPError` stays an `HTTPError`, a `ReadTimeout` a
`ReadTimeout`; one cached class per wrapped type, picklable through `__reduce__`), carrying `responses`,
`envelopes`, `records_applied` (resume at `data[records_applied:]`) and `failed_request_may_have_applied`. A
failed first request raises the plain error. A request's records count in `records_applied` once its first page
answered. An error of the auth-header fetch on a later request reads `failed_request_may_have_applied=False`, as
in the batched path. The v1 type-curve writes (`type_curves_v1_compatibility._write_v1_stage`) send each stage
through `_request_items_pages_chunks` and read the responses themselves: `records_applied` counts within the
stage's own records, the records after the failed request get `mayHaveApplied: False` ("not sent"), and from the
first unreadable envelope on every record reads `mayHaveApplied: True`. A readable envelope whose `results` length
differs from its request's records marks every record of that request `mayHaveApplied: True` (`code` 0, no
positional pairing; `_batch`'s length rule). `_write_v1_stage` catches every `Exception`, so a failed stage keeps
the earlier stages' results; it passes its own `_HeaderFetch` (`header_fetch=`) so an auth-header failure on the
stage's first request reads `mayHaveApplied: False`. The assignment writes still refuse above their cap rather than
split. Pagination is automatic:
both loops follow `_next_page_url_on_request_origin` over `get_next_page_url(response.headers)` (`_transport.py`,
re-exported by `base.py`; it accepts `; rel="next"` with a space,
which the replaced `combocurve-api-v1` parser did not) until exhausted. Auth headers are re-fetched through `self._auth_headers()` (which serialises the token refresh
under `_auth_lock`) before every individual request, the batched-write workers included.

**Type vocabulary** (defined in `base.py`, re-exported from `__init__.py`): `JsonValue` — the recursive
JSON-value union (`str | int | float | bool | Sequence[JsonValue] | Mapping[str, JsonValue] | None`, spelled
with `Union` because the alias is evaluated at runtime; the container arms are the covariant
`Sequence`/`Mapping` so concrete `list[...]`/`dict[...]` payloads type-check despite `list`/`dict`
invariance) — `Item` (= `dict[str, JsonValue]`, one API object), `ItemList` (= `list[Item]`). Endpoint
methods take and return these, not custom model classes — responses stay as plain dicts. Write methods
(POST/PUT/PATCH) return `list[WriteResponse]` (the 207 envelope), not `ItemList`.
(`PrimativeValue`/`IterableValue` were removed in 2.0.0 — they could not express `null`, arrays of objects,
or nested arrays; `JsonValue` subsumes both.)

Because `dict` is **invariant** in its value type, a `dict[str, str]` literal is not an `Item`. Annotate
test/helper literals as `Item` / `ItemList` explicitly rather than letting them infer.

**List ordering goes through `_keysort`, and its correctness argument is easy to break.** Every `get_*`
list method sorts via `APIBase._keysort(items, order)`, where `order` maps key → position. The key is
assembled by **writing** each value to `order[key]`; reading `values[order[key]]` instead applies the
*inverse* permutation. Those two agree only when `order` composed with the payload's own JSON key
sequence is self-inverse — a property of the data, not of `order`. **ComboCurve does not serialize keys
uniformly**: projects/scenarios/forecasts arrive `createdAt, id, name, updatedAt` (self-inverse, so they
were fine), while econ models, type curves and wells lead with `id`, and econ runs arrive
`id, runDate, status` — none self-inverse, so those four groups were silently sorted by `updatedAt` /
`status` until 2.1.0. **Do not reason about this from the bundled docstring examples.** They come from the
Postman collection and disagree with live data for several endpoints — the shipped type-curve example is
`id, name, updatedAt, createdAt` while live is `id, name, createdAt, updatedAt`, which points at a
different sort key. Nor are the examples uniformly alphabetical (wells lead with `dataSource`, productions
with `date`). Verify arrival order against the live API, per endpoint, and re-derive the permutation —
`name` and `wellName` behave identically under live key order, so an argument about one does not transfer
to the other by analogy.
Do not "simplify" `sort_by_key` back to an indexed read. Two more things it does deliberately: it
**mutates the items it sorts**, padding absent ordering keys with `None` (callers have always seen those
fields in returned payloads), and it **validates `order` once per call**, rejecting negative or duplicate
positions — both silently corrupt the key. Gaps are legal and pad as `''`.

The orderings are single-sourced as `base.LIST_SORT_ORDER` and `base.WELL_LIST_SORT_ORDER` (plus small
module-private ones for econ runs, productions, forecast volumes, representative wells). Reuse them; do
not re-inline a literal. `company_models.SORT_ORDER` is a backwards-compatible alias for
`LIST_SORT_ORDER`, kept bound because it is an importable name in a public module.

**Per-endpoint pattern.** Within each module, every endpoint is expressed as a pair: a `*_url(...)` builder
that assembles the path (and appends query string via `_build_params_string`), and the public API method
that calls the builder, sets `params = {'take': GET_LIMIT}`, and dispatches through a `base.py` helper.
Methods that return a single object index `[0]` off the `ItemList`. Each public method's docstring carries
the matching `https://docs.api.combocurve.com/#<anchor>` link — keep this when adding methods.

**Docstrings state behavior and the scope of its evidence; `# Provenance:` comments hold the date.** A docstring
says what the route does, and keeps how far the evidence reaches, without a date: "seen on one well", "on every
project read", "at project scope only", "in the 3,695 outputs read". Never state a single observation as the
route's contract. The date, the tenant and the probe details go in a `# Provenance:` comment directly above the
`def` or class. No environment names (dev or production tenant) appear in a docstring. A docstring claims no
more than the Provenance comment above it records; when you narrow the comment, narrow the docstring. A wait
method's docstring keeps the typical job duration as a guide for `timeout_seconds`, also without a date.

**Those are TWO query-parameter channels, and `requests` appends rather than merges them.** The `filters`
handed to the url builder are baked into the url string by `_build_params_string`; `params` is passed
separately to `requests` (`take`, plus `concurrency` on the econ-run monthly-export routes). A key present
in both — in practice `take`, which callers legitimately pass as a filter — used to arrive twice (`?take=50&take=200`), and the API rejects the pair outright
(`TypeError: `50,200` is not a valid number`) rather than picking one. `_drop_params_already_in_url`
reconciles them once, in `_request_with_retry`: **the url wins**, so an explicit filter overrides the
method's default page size. Do not re-introduce a second reconciliation point, and do not assume a value
passed in `params` survives — if the url already carries that key, it is dropped. Note the batched-write
path does NOT funnel through `_request_with_retry`: `_send_one_chunk` -> `_transport._send_batch_chunk` calls
`_send_request` directly and has its own status retry loop. It passes no `params` today, so nothing is wrong —
but a query parameter added there would not be reconciled.

**Connection failures: a write is never sent twice.** The transport policy lives in `_transport.py`
(`base.py` re-exports the moved constants and functions, so `from combocurve_api_helper.base import
_send_request` still works; not `_whole_chunk_failure`, now in `_batch.py` with a new signature, nor
`_LINK_HEADER_ENTRY`. A re-export is an import only: patching `base._send_request` does not intercept the
transport, which looks names up in `_transport`; patch `_transport._http_request` or the `_transport` name): the timeout, retry and deadline constants, the connection policy, `_send_with_status_retries` (what
`APIBase._request_with_retry` calls) and `_send_batch_chunk` (what `APIBase._send_one_chunk` calls; the 207
body is parsed by the pure `_batch.chunk_from_207_body`). `base.py` keeps `APIBase`, the types and the sort
orders. **Every API request goes to `requests` through one function, `_transport._http_request`** (the OAuth
token POST in `auth.py` calls `requests.post` itself), on a
`requests.Session` kept per thread (`_thread_session`, since 2026-12-14), so a run reuses its connections. Per
thread, not per client: `requests` does not document `Session` as thread-safe and the batched-write workers send
from several threads; the client holds no session, so a pickled client is unaffected. A session is used only in the
process that made it (a forked child gets a new one) and refuses every cookie, as the per-call sessions of
`requests.request` did. A write (POST, PUT, PATCH, DELETE) after more than 30 s with no request on its thread
(`_WRITE_IDLE_SECONDS`) goes on a new session: a pooled connection dropped while idle would fail the write in a way
that cannot be sent again safely. The thread keeps the `weakref.finalize` that closes its session with the thread
(`_thread_sessions.finalizer`); a replacement detaches the old one, so closed sessions do not pile up. Reads keep the pool (a GET is retried). **Patching `requests.request` intercepts nothing**; the test doubles replace
`_transport._http_request`. `_send_request` sends both ComboCurve paths through it; `_send_to_external_url`
(a non-ComboCurve host) sends through it too, sharing `_retry_connection_failures` with `_send_request`. It sets
`_REQUEST_TIMEOUT_SECONDS` (without a timeout, a stalled connection blocks forever) and sends a request again after a connection failure only when the request never reached
the server (connect timeout, refused connection, DNS failure) or is a GET/HEAD. A POST/PUT/PATCH/DELETE
that failed after it was sent raises: the server may have applied it, and a second send could create the
records twice. Do not widen this to a blanket retry on `ConnectionError`. The same rule holds for status
retries: 502/503/504 are retried for GET/HEAD only (`_gateway_retry_allowed`), because the gateway can time
out after the server applied the write; 429 is retried for every method. One call has a 600 s
wall-clock budget (`_CALL_DEADLINE_SECONDS`) across every retry, and an honoured `Retry-After` is capped at
120 s (`_MAX_RETRY_AFTER_SECONDS`); a retry whose pause would reach the deadline is not made. The direct
single-object calls in `directional.py`, `exports.py` and `forecasts.py` (eight sites) also send through
`_request_with_retry`, so they have the timeout and the retries (since 3.0.0; `tests/test_single_object_requests_use_the_transport.py`;
todo item closed: `docs/todo/closed/direct-requests-calls-bypass-timeout-and-retry.md`). A request to a
non-ComboCurve host (the signed shapefile upload URL) goes through `_transport._send_to_external_url`, which
sends only the caller's headers (never the API key or the bearer token) with the same timeout and
connection-failure policy.

**Batched writes (`_request_batched`) never lose a chunk's result.** `_transport._send_batch_chunk` turns every
`Exception` of a chunk into a whole-chunk failure (placeholders built fresh per record, so none share a nested
list); `KeyboardInterrupt` and `SystemExit` propagate. `may_have_applied` is True for a 5xx on a write (a 500 is not
known to be atomic), a 2xx whose body is not a 207 envelope with a `results` list, a connection lost after the send,
and any other error after the send; False for a 4xx, a request never sent, and an error from the auth-header fetch
(it comes before the send). A 2xx whose `results` list differs in length from the chunk's records is a whole-chunk
failure with `may_have_applied`: the results cannot be paired with the records. A `results` element that is not an
object keeps its position as a failed placeholder with `mayHaveApplied` True (dropping it shifted every later
result against `data`). No placeholder built from a 2xx answer carries a 2xx `code`: it has `code` 0 (an error
status keeps its status). A chunk's `failed_count` is the larger of the failures counted from its per-record
results (`_batch._record_failed`: status `Error`, a non-empty `errors`, or a non-2xx int `code`) and the
envelope's int `failedCount`; `success_count` is the rest (`successCount` is not read). `BatchChunk.may_have_applied`
is also True when any record result carries `mayHaveApplied: True`; `is_chunk_failure` stays False for such a
chunk. `BatchChunk.is_chunk_failure` is also True for status 0 or >= 400 with an empty body. An
exception that still leaves a worker is recorded in `_request_batched` as a failure with `may_have_applied` for a
write. An `on_progress` that raises does not stop the batch: `BatchProgressCallbackError` (exported, with `.result`)
is raised after the last chunk.

Relatedly, `_build_params_string` percent-encodes and drops `None` values, so callers must NOT pre-encode.
It keeps `,` literal and encodes a space as `%20`, not `+`: `econ_runs` comma-joins its `columns` filter,
a wire format live-verified unencoded. Don't "fix" that back to the `urlencode` default.
**A comma join is not a list in general.** The econ-model unassign route and `delete_scenario_wells` answer
400 ("`a,b` is not a valid ObjectId") to a comma-joined `wells`, and the forecast-output and production
`well` filters answer 400 to a comma-joined value too; they take one key per value, which
`_build_params_string` writes for a sequence value (live 2026-11-05, 2026-11-20 and 2026-11-21). Worse, the
qualifier DELETE reads a comma-joined `qualifierNames` as ONE name and answers 204 with `X-Delete-Count: 0`
(live 2026-12-08), so `delete_scenario_qualifiers` splits its strings and sends repeated keys. Check each route
before you join.

**Repeated filters are capped at 100 values per request** on the production, forecast-output, forecast and
root volume, scenario and inventory-scenario model and econ-model assignment, and well-incremental routes, and the forecast-configurations bulk
DELETE (101 is a 400 or 500, verified live). `APIBase._filter_value_batches` de-duplicates a longer list and
splits it into batches of 100; `_get_items_in_value_batches` / `_count_items_in_value_batches` are the shared
get/count loops over those batches. A `skip` or `cursor` filter with more than one batch raises `ValueError`
(it would apply once per batch; `APIBase._paging_filters_in` is the shared test). An empty list is refused
with `ValueError`: `_build_params_string` drops it, so the request would read or count every row. So is a list
with a blank element (it would go out as `well=`); the values (all ids) are sent as text, stripped.

**One blank-id rule: a blank value is refused, never dropped.** `APIBase._is_blank` (`None`, a value not equal to
itself, i.e. a float NaN or pandas `NaT`, tested without importing pandas, an empty container, or a value whose
text, `str()` for a non-`str`, is empty or only whitespace) is the one predicate
behind `_require_nonblank_id`, `_optional_nonblank` (a filter that may be `None`), `_require_id_sequence`,
`_split_ids`, `_filter_value_batches`, `_require_any_filter`, the name and date helpers below,
`production._delete_filters` and `_refuse_delete_of_a_blank_id`. A filter that is `None` is left out; one that is
given but blank raises `ValueError` naming the caller's keyword (dropping it widened a delete: `chosen_id=''` with a
real `data_source` deleted by data source alone, through 3.3.1). What holds, and no more: **an id is a `str` or an
integral number, not a `bool`** (`_is_id_value` / `_require_id_type`; `_as_integer` takes an `int` or any type with
`__index__`, such as `numpy.int64`); the id helpers refuse a `list`, `bytes`, a `float` or any other type with
`ValueError` naming the keyword (or `keyword[i]` for an element), and send an id as text, stripped (an integral
number as `str(int(value))`; `_require_whole_number` takes the same numbers and returns an `int`). **Names are not ids**: a scenario, type-curve, saved-combo or qualifier name
(`_require_nonblank_name`, `_optional_nonblank_name`, `_split_names`, `_require_any_filter(..., names=...)`) is a
`str` only (`_require_name_type`), refused when blank and sent as given. A date filter (`_optional_nonblank_date`:
the production and production-comment delete dates, the econ-run `startDate` / `endDate` / `date`) is a `str`, a
`datetime.date` or a `datetime.datetime`, sent as its `str()`, stripped. Path ids in the url builders are NOT
stripped, and are refused when blank only on a delete (`_refuse_delete_of_a_blank_id`). **Ids inside request
BODIES** (the assignment `wellIds`, the inventory-plan and shapefile PATCH record `id`) are checked (blank or not
an id raises `ValueError`) but sent as given, unstripped: the caller's dicts are not modified. An assignment DELETE
record must name its `model`, and its `qualifierName` when it has the key.

**An empty write is refused in `_request_items_pages_chunks`**: an empty `data` (except a DELETE with no
`chunksize`, which goes as one request with no body), and a `chunksize` below 1. `_request_batched` refuses its
own. A route that takes no body sends through `_send_for_item` (`post_econ_run_monthly_export`). Do not add
per-site `_require_records` checks in front of `_post_items` / `_put_items` / `_patch_items`. Its callers are
`_records_from`, the assignment DELETE checks (`_require_assignment_delete`), one `_send_for_item` body
(`patch_production_comment_types`) and the v1 type-curve writes. `_send_for_item` is the one single-object
helper (the type-curve mixin uses it too): an object body as it is; a list body's first element when that is an
object, else `{}`; `{}` for any other JSON value; for an empty body (a 204 included) or a body that is not JSON,
`{}` on a write (the write was applied; raising would report it failed) and `ValueError` on a GET or HEAD (a read
applied nothing, and no object is not an empty object).

**ComboCurve's project-scoped root volume listing was wrong until 48.1; the helper reads it checked.** With
`project` and no `forecast`, `/v1/forecast-{daily,monthly}-volumes` returned short pages with no next link and
repeated and dropped `(forecast, well)` pairs on every dev project above 200 rows, while the HEAD count matched
(2026-11-20 and 2026-11-21); 3.3.0 and 3.3.1 read such a scope one forecast at a time. 48.1 fixed the route (dev
2026-12-08: exact on projects up to 24,798 monthly and 3,983 daily rows), so `get_root_forecast_*_volumes` read
the one project listing again, but keep the check: `RuntimeError` when the total differs from the project count
(skipped when another filter narrows the read) or a `(forecast, well)` pair repeats (the old defect kept the total
right, so the count alone cannot catch it). Do not drop the check. `project` with `well` is still read one forecast
at a time: the server answers 400 to that pair (2026-12-08). See
`docs/todo/closed/project-scoped-root-volumes-repeat-and-drop-rows.md`.

**Async jobs share one poll helper, `APIBase._wait_for_job`**, which waits while the status is `pending` or
`running` (`base.RUNNING_JOB_STATUSES`). The first pause is `poll_seconds`; each next one is 1.5 times longer, up
to 10 s (`JOB_POLL_GROWTH`, `JOB_POLL_MAX_SECONDS`; a longer `poll_seconds` is kept), and the last pause is cut so
that the final poll lands on the timeout. Observed final statuses (dev, 2026-11-21/22): shapefile and formation
jobs and forecast exports end `successful`, econ exports end `complete`, and every kind fails as `failed`;
an unknown export job id answers 200 with `failed`, not 404. A delete by id whose route answers 204 with an
empty body must return `_delete_headers(url)`, never `_delete_items` (which parses the body and raises).

**`APIBase.iter_pages(url, params)` is the public page iterator** (lazy, ComboCurve order, unsorted);
`_get_items_iterator` is deprecated (2026-12-14; removed in a 3.x release, not before 2027-01-31): it delegates to
`iter_pages` and emits its `DeprecationWarning` on the first read, not at the call, so it stays lazy. Nothing in
`src/` calls it, and the downstream MCP server calls only `iter_pages` (checked 2026-12-14); use `iter_pages`.
`iter_pages_with_next_link(url, params)` yields the same pages as `Page(items, next_url)`, so a caller can see
whether a next page was offered without requesting it; `iter_pages` yields `page.items` from it. Both follow
`Link` through the one private `_request_pages_with_next_url` (the chunked-write loop,
`_request_items_pages_chunks`, is the only other `Link` follower). Never name a public method `*_url` unless it
is a url builder: the route audit (`tests/route_manifest.public_method_names`) skips every `*_url` name.

**Route paths are hand-written and were wrong FIVE times.** `forecast-monthly-volumes`,
`forecast-daily-volumes`, `wells-identifiers`, `type-curves/{id}/fits/daily` and `.../fits/monthly` all
shipped misspelled through 2.1.0 and 404'd with `{"code": 5, "message": "Method does not exist."}` (an undefined route under a project answered
`{"message": "The current request is not defined by this API.", "code": 404}` on 2026-12-10). Three
were found by hand; the last two only fell out of the mechanical check. `tests/test_route_paths.py` now
resolves each method's `docs.api.combocurve.com/api/<slug>` docstring link to its Postman collection item
and asserts the paired `*_url` builder produces that item's path — run it (network-gated, like
`test_docstring_slugs.py`) rather than eyeballing a new route literal.

**Route coverage lives in `tests/route_manifest.json`**: one entry per collection operation (546), with its
`status` (`wrapped` by a named method, `gap`, `retired`, `not-via-method`); on 2026-12-08 528 are wrapped, 17
are retired, 1 is not-via-method and none is a gap. Regenerate it with `python scripts/generate_route_coverage.py` after any method or collection
change; `--check` exits 0 (current), 1 (stale) or 2 (collection unavailable), like `generate_docstrings.py`.
`tests/test_published_routes_are_wrapped.py` fails when the committed file differs from what the generator
would write, or a status disagrees with what the methods send. To wrap a gap, add the method, regenerate, and
the route turns `wrapped`. Matching (`tests/route_manifest.py`): an id parameter (`:id`, `:...Id`, written
`:p`) matches only a placeholder id the audit sent, never a literal segment; a literal-valued parameter
(`:econName`, `:collection`, `:phase`, ...) keeps its name in the manifest and matches any one segment; a sent
request counts only toward the most specific template. The audit calls every public method once on a fake
transport; a method that needs a real argument gets an `ARGUMENT_OVERRIDES` entry, and every exception it
raises must be in the reviewed `EXPECTED_EXCEPTIONS`.
All three network tests read the collection through `tests/postman_collection.py`, which fetches it
once per session and skips the caller when it is unusable; a new collection test uses it rather than
its own `requests.get`. Offline transport doubles live in `tests/http_fakes.py`
(`install_recording_transport`); they and the route audit's `Recorder` replace `_transport._http_request`.
`scripts/generate_route_coverage.py` imports `tests/route_manifest.py`, `tests/postman_collection.py` and
`tests/http_fakes.py`, so none of them imports pytest at module load (`postman_collection.collection_requests`
imports it inside; `http_fakes` quotes `MonkeyPatch`); `tests/test_route_coverage_script_imports.py` runs the
script with pytest blocked.

**Resource nesting mirrors the REST hierarchy** and is threaded through method arguments:
`projects` → `projects/{project_id}/scenarios` and `projects/{project_id}/forecasts` →
`.../scenarios/{scenario_id}/well-assignments`. So scenario/forecast methods take `project_id`, etc.

**Type curves are on `/v2` (3.0.0).** `typecurves.py` is the native v2 mixin; it uses
`API_BASE_URL_V2`. `type_curve_conversions.py` holds the pure v1<->v2 conversions.
`type_curves_v1_compatibility.py` (`TypeCurvesV1Compatibility(TypeCurves)`, in `ComboCurveAPI`'s
bases) keeps the deprecated v1 behavior until at least 2027-01-31; remove it by deleting the module
and listing `TypeCurves` again. v2 traps verified live 2026-11-05: `regressionType` is rejected on a
fit phase; `PUT /fits` deletes phases left out; a `linear` segment read back verbatim is stored with
a different `qEnd` (`fits_for_put`); a `1_to_1` normalization read is refused on write
(`normalization_for_put`); migrated lookup tables have new ids. The v2 operations are in the Postman
collection since 2026-11-12; their docstring links use the collection names (`get-v2-type-curves`, ...).

**Bundled reference data** lives in `assets/`: `wellHeader.json` populates `APIBase.REFERENCE_WELLHEADER`
and `WELLHEADER_COLUMNS` (lowercased-name → canonical-name map); `econModels.json` populates `ECON_MODELS`.
Each `econModels.json` entry carries `hasCompanyRoute` (false for Emission and FluidModel: ComboCurve has no
company route for them; verified live 2026-09-30) and `hasQualifiers` (false for GeneralOptions and
FluidModel: `econName=generalOptions` and `econName=fluidModel` on the scenario qualifier route answered 200 `{}`,
while capex, escalation and depreciation answered a list, dev 2026-12-14; the C# SDK's claim that escalation and
depreciation hold no qualifiers was contradicted). An econ name in any of its three forms, without case, resolves
to its entry (`APIBase._econ_model_entry_in_any_form`; `_econ_model_entry` and the url builders take every form,
and no two entries share a form). `get_scenario_qualifiers_url` sends the camelCase `qualifier` form and raises
`ValueError` for an unknown name or a name without qualifiers (`APIBase._qualifier_econ_name`);
`get_scenario_qualifiers` answers a known type without qualifiers with `{}` and sends nothing (the probed answer).
`get_inventory_scenario_qualifiers_url` (a route never probed) sends any known type's camelCase form, with no
`hasQualifiers` check, and raises only for an unknown name.
`package-data` in `pyproject.toml` ships these in the wheel.

**Module sizes / where the bulk is** (methods, `*_url` builders included, 2026-11-22): `_models_generated.py`
(232, the per-type econ-model methods; `models.py` itself is empty) and `company_models.py` (69) dominate --
these build econ-model assumptions. `scenarios.py` (52), `shapefiles.py` (40), `forecasts.py` (39), `wells.py`
(35), `typecurves.py` (34), `formations.py` (30), `production.py` (29) and `root.py` (29) follow.
`directional.py` (10) is small.

**Econ-model CSV mappers** live in the `econ_models/` subpackage (hand-written, NOT generated — distinct
from the generated CRUD methods below). Each econ-model type has a mapper subclassing the `EconModelMapper`
ABC (`econ_models/base.py`). Row level (one model): `to_row_dicts(model, context=None)` flattens an API model
dict into a list of CSV-column-keyed row dicts, `from_row_dicts(rows)` reconstructs the API payload. File
level (whole multi-model CSV): `to_csv(models, context=None)` / `from_csv(source)` convert to/from CSV text,
`read_csv(path)` / `write_csv(path, models)` to/from a file — all implemented once on the base over the row
methods. Plus a `columns` list (the exact CSV header) and an `econ_model_type`. Look one up with
`get_mapper(econ_model_type)`; `MAPPERS` registers all 11 types (StreamProperties, Differentials,
ProductionTaxes, Expenses, Capex, ReservesCategory, Pricing, Dates, OwnershipReversion, ActualOrForecast,
Risking). `to_row_dicts` keys every row by the full `columns` list, so a CSV round trip is lossless; value
formatting (numbers, dates, enums, escalations)
is centralized in `econ_models/formats.py` with matching `*_to_csv` / `*_from_csv` helpers, and the shared
header is `econ_models/csv_columns.py` `COLUMNS`. **The `get_mapper` / `MAPPERS` key is the PascalCase
`econModelType`** (see the name-forms section above), not the kebab route or camelCase form.

**Number form is a decision, not a CC match.** Each mapper declares `float_columns` (rates, prices,
percents, $ amounts, WI/NRI, multipliers): those write `9.0` (`num_to_csv_float`) and read back as
`float` (`csv_to_float`); offsets, periods and counts stay integers. CC's own export writes the form
CC stores (`9` or `9.0`), and the API's JSON drops `.0`, so no rule can reproduce CC's text from API
data. The real-export gate (`test_fixtures.py`) therefore compares `float_columns` by number and
every other column as exact text. A new mapper column holding a float quantity goes in
`float_columns`; `test_float_columns.py` lists them all.

## Adding a new endpoint group

1. Create `src/combocurve_api_helper/<name>.py` with a class subclassing `APIBase` (and `Item`/`ItemList` from `.base`).
2. Import it and add it to the `ComboCurveAPI` base-class list in `__init__.py`.
3. Follow the url-builder + api-method pairing above. Each docstring links to its operation with
   `https://docs.api.combocurve.com/api/<operationId>`; `Example response:` / `Example data:` JSON is
   generated (see Generated content) -- write the description + link, leave example JSON to the generator.

`__version__` is set manually in `__init__.py` and is the source setuptools reads (`pyproject.toml`
`[tool.setuptools.dynamic]`); bump it there when releasing. `make publish` uploads whatever version
`__init__.py` carries.

Releases (pushes to `main` and PyPI publishes) are recorded in `releases.json`; read it before a version
bump, and add an entry after each push or publish succeeds (skill `code-fix:release-ledger`).

A release updates every changelog of what it releases. Changelogs: `CHANGELOG.md` (the only one; move its
`[Unreleased]` entries under the new version's heading).

## Generated content (do not hand-edit)

Three build-time generators keep source in sync with external sources; each has a freshness test that
fails when the committed output is stale. Run all three at once with `scripts/codegen.sh` (or
`scripts/codegen.ps1`).

**The two generated modules are excluded from the ruff FORMATTER only, not the linter**
(`[tool.ruff.format] exclude`, with `force-exclude = true` so an explicit-path invocation such as a
pre-commit hook or format-on-save cannot reformat them and break the byte comparison). `ruff check`
still covers them, so the generators must emit lint-clean source. **If lint flags a generated file, fix
the template in `scripts/`, never the output** — editing the output makes the freshness test fail.

- **`scripts/generate_model_methods.py`** -> `_models_generated.py`: per-type econ-model CRUD +
  assignment methods expanded from `assets/econModels.json`. Edit the JSON, re-run, commit
  (`tests/test_generated_models.py`).
- **`scripts/generate_csv_functions.py`** -> `econ_models/_csv_generated.py`: the per-type CSV
  convenience functions (`<type>_to_row_dicts` / `<type>_from_row_dicts` row level,
  `<type>_to_csv` / `<type>_from_csv` whole-file, and `get_<type>_mapper`), expanded from
  `assets/econModels.json` + the mapper registry. Re-run after adding a mapper or changing the JSON,
  commit (`tests/econ_models/test_csv_generated.py`).
- **`scripts/generate_docstrings.py`** rewrites the `Example response:` / `Example data:` JSON blocks
  in docstrings -- and the shared module-level `*_response` / `*_data` constants appended via
  `__doc__ +=` -- from the **Postman collection** (a superset of the published OpenAPI spec, a Swagger 2.0
  file last modified 2025-04-30 that lacks 219 of the collection's 546 operations, 48.1 included, as of
  2026-12-08; ComboCurve's C# SDK docs at csharp.devs.combocurve.com are newer than it). The collection's `<type>` placeholders
  are filled with realistic, deterministic spoof values (numbers as numbers, bools as bools, ISO dates,
  ObjectId-like ids) and duplicated array items are collapsed (see the literal-strings note below), so a docstring shows the response's
  key/value shape without a live call. Each method maps to its operation via the
  `docs.api.combocurve.com/api/<slug>` link (slug == the collection item name). Shared constants use
  their first (representative) method. Refresh with `python scripts/generate_docstrings.py`; `--check`
  exits 0 (fresh), 1 (stale), or 2 (collection unavailable) (`test_docstrings_current.py`, network-gated).
  (The OpenAPI spec has *real* example values; if it ever catches up on coverage, switching the source
  back would give real instead of spoofed values.)

  **Literal (non-`<type>`) strings in the collection are re-drawn at random on every publish**: enum
  picks (`exportType` took three different values in three publishes) and faker values (ObjectId-like
  ids, garbage dates such as `01/0363`, sentences). `fill` marks them all `EnumLiteral`; a committed
  block that differs only at those positions is kept as-is, and array elements that differ only at
  those positions collapse to one (so a `phases` or `series` list shows one element, not several).
  `--check` goes stale on a change of shape, keys, array length or placeholder type, not on a re-draw.
  Exception: an array that collapsed to one element cannot show a change of its length (the docstring
  holds one element either way).
  The costs: an enum member that ComboCurve removes stays in a docstring until something else in that
  block changes, and a position that changes from a `<type>` placeholder to a literal is not detected
  (the committed spoof string is accepted as a draw).

  **A marker with no collection example fails `--check`** (exit 1, naming it), unless it is listed in
  `ALLOWED_UNSOURCED_MARKERS` in the script; an allowlist entry whose marker gained an example or no longer
  exists also fails, so the list cannot go stale. Add a marker only where the operation has a saved 2xx
  example of that kind (a HEAD, or a DELETE answering 204, has none).

  **Exit 1 vs 2 is load-bearing** — the freshness test reads 1 as "the docstrings are stale" (failure)
  and 2 as "skip". So *every* failure to obtain a usable collection must raise `CollectionUnavailable`
  and reach exit 2, not escape as a traceback: `OSError` (offline, DNS, TLS — a malformed cert in the
  Windows store breaks `ssl.load_default_certs`), `http.client.HTTPException` (which does **not** derive
  from `OSError` — a truncated `Content-Length` read raises `IncompleteRead`, and this endpoint serves
  `Content-Length`), a non-JSON body, valid JSON that is not an object, and an object with no top-level
  `item` list. That last one is the dangerous case: it yields zero examples, so every marker looks
  "unsourced" and `--check` would exit **0**, passing the test having verified nothing. The same holds
  for a valid collection that matches no marker (empty, or every operation renamed): `main` exits 2 when
  no marker matched. A bad local `--collection PATH` deliberately still raises, so a typo is not
  mistaken for "offline".
