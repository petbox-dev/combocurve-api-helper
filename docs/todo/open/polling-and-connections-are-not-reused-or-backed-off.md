# Job polling and connections are not backed off or reused

Severity: low
Opened: 2026-11-22
Updated: 2026-12-14 (three of the four parts fixed; only the read concurrency stays open)

## Still open

- The per-forecast root volume read and the 100-value batches are read one after another; a small thread pool
  would cut wall time, but `_request_with_retry` has no shared 429 state, so concurrent reads would each back
  off alone. Blocked on a read-route rate limit from ComboCurve. This is the only open part of this item.

## Fixed 2026-12-14

- Poll backoff: `APIBase._wait_for_job` pauses `poll_seconds` first, then 1.5 times longer each poll, up to
  10 s (`JOB_POLL_GROWTH`, `JOB_POLL_MAX_SECONDS`; a `poll_seconds` above 10 s is kept). The last pause is cut so
  that the final poll lands on the timeout. A 70 s forecast export now takes 11 polls instead of about 36
  (`tests/test_shared_request_helpers.py`).
- Connection reuse: `_transport._http_request` sends every request on a `requests.Session` kept per thread
  (thread-safe without a lock for the batched-write workers; the client holds no session, so pickling is
  unaffected; a forked process makes its own; cookies refused, as before). The test doubles
  (`tests/http_fakes.py`, the `tests/route_manifest.py` `Recorder`) replace `_http_request`
  (`tests/test_transport_session.py`).
- `scripts/generate_route_coverage.py` no longer imports pytest: `tests/postman_collection.py` imports it inside
  `collection_requests`, and `tests/http_fakes.py` quotes `MonkeyPatch`
  (`tests/test_route_coverage_script_imports.py` runs the script with pytest blocked). The modules stay in
  `tests/`; `scripts/generate_docstrings.py` still keeps its logic in the script.

## What would unblock the open part

A read-route rate limit from ComboCurve, and a 429 state shared across the read threads (like
`_batch._RateLimitState` for the batched writes).

## Files

`src/combocurve_api_helper/base.py` (`_get_items_in_value_batches`), `root.py` (per-forecast volume read)
