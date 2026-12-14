# Batched write results can read clean, or be lost after records were applied

Closed: 2026-12-14 -- settled by: all five gaps fixed in `_batch.py`, `_transport.py` and `base._request_batched`: a non-envelope 2xx is a whole-chunk failure with `may_have_applied=True`; every `Exception` of a chunk becomes a whole-chunk failure (an auth-header error reports not applied), with a per-future fallback; a 5xx on a write reports `may_have_applied=True`; `is_chunk_failure` is True for status 0 or >= 400; placeholders are built fresh; an `on_progress` error is raised after the last chunk as `BatchProgressCallbackError` carrying the result
If this was wrong, you will see: a batched write (`put_forecast_parameters_batched`, `put_project_monthly_productions_batched`) reporting `ok=False` with chunks whose message says "not a 207 envelope" while the server holds every record, i.e. a live route that answers a 2xx without a `results` list

Severity: medium
Opened: 2026-11-22

## Settled (2026-12-14)

Tests: `tests/test_transport_module.py` (non-envelope bodies, an empty `results` list still read, `is_chunk_failure`
by status, unshared placeholders), `tests/test_batch_write.py` (no-JSON 2xx, 500 vs 4xx, empty error body, the
50-record probe with the second token fetch raising, an unexpected error after the send, a worker that raised,
`KeyboardInterrupt` not swallowed, `on_progress` raising). Each fix was reverted by hand and a test failed.

Not checked: "no live write route answers a 2xx without a per-record `results` list". No live call was made; the
two `_request_batched` routes (forecast parameters PUT, project monthly productions) are documented with the 207
envelope. The symptom above is what a counter-example would look like.

## What happens now

Two pre-existing gaps in the batched write path (`APIBase._request_batched`, `_batch.chunk_from_207_body`),
moved unchanged from `base.py` into `_transport.py` / `_batch.py` on the missing-api-routes branch:

1. A 2xx chunk whose body is not a 207 envelope (`None`, text, a list, an object with no `results`) reads as
   `success_count=0, failed_count=0, results=[]`. `BatchWriteResult.ok` is then True, and `results` stops
   lining up with `data` for every later chunk. `tests/test_transport_module.py`
   (`test_body_that_is_not_an_envelope_reads_as_empty`) pins that reading.
2. An exception other than `requests.RequestException` in a worker (a `ComboCurveAuthError` from a token
   refresh, an exception from `on_progress`) leaves `future.result()` and discards the whole result. Probed
   offline (code-fix 2026-11-22): 50 records in chunks of 10, the second token fetch raising; four chunks
   (40 records) were sent and the caller got only the exception, with no `may_have_applied` data.

Found by the same run's review (also pre-existing, `_transport.py` / `_batch.py`):

3. A write chunk answered with a 5xx other than 502/503/504 (a 500) is reported `may_have_applied=False`,
   which reads as "safe to resend"; nothing records that a ComboCurve 500 is atomic.
4. `BatchChunk.is_chunk_failure` is False for an HTTP error with an empty body (`error_message = ''`).
5. `_whole_chunk_failure` placeholders share one nested `errors` list (`dict(placeholder)` is a shallow copy).

## What was ruled out

Neither is a defect the branch introduced (byte-identical logic at `325478a`).

## What would unblock it

A decision on the shape: mark a non-envelope 2xx chunk as failed with `may_have_applied=True` (and invert the
pinning test), and catch every exception per chunk into `_whole_chunk_failure(..., may_have_applied=True)`.
Check first that no live write route answers a 2xx without a per-record `results` list.

## Files

`src/combocurve_api_helper/base.py` (`_request_batched`), `src/combocurve_api_helper/_batch.py`,
`src/combocurve_api_helper/_transport.py` (`_send_batch_chunk`), `tests/test_transport_module.py`
