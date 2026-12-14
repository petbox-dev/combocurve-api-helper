# Chunked writes lose the earlier envelopes when a later request fails

Severity: low
Opened: 2026-12-08

## What happens now

`_request_items_pages_chunks` sends a `data` longer than its `chunksize` as several requests in order. If
request k fails (a 4xx or 5xx after retries, or a connection failure after the request was sent), it raises, the
earlier requests stay applied, and their 207 envelopes are lost with the exception. The traceback does not say
that requests 1 to k-1 were applied. 3.4.0 split about 20 more write groups this way (scenarios, qualifiers,
saved combos, scenario lookup tables and wells, projects, embedded lookup tables, forecast configurations,
ownership qualifiers, econ models, forecasts, forecast volumes and the 48.1 modules); wells, type curves and
`put_forecast_parameters` did already. `post_directional_surveys_batch` splits at 250 since 2026-12-13.

## Evidence

Offline, 2026-12-08: `post_scenarios('p', 25 records)` with a 500 on the second request sends `POST` of 20 and
of 5 records, then raises `HTTPError`; the first envelope is not reachable. The behaviour is documented in the
docstring of `_request_items_pages_chunks` and in the 3.4.0 changelog.

## Blast radius

A caller that retries the whole list after the error writes the first records twice. For upserts that changes
nothing; for creates (ownership qualifiers, forecasts, forecast configurations, projects) it depends on
whether the route enforces unique names, which is unverified. A connection failure after send is never resent
(`CLAUDE.md`), so the retry is the caller's.

## What would unblock it

Raise an exception that carries the envelopes already received and the number of records applied (a subclass
of the error that is raised now), so a caller can resume from the failed chunk. Decide whether the assignment
writes, which refuse above their cap for this reason, should split too once that exists.

## Files

`src/combocurve_api_helper/base.py` (`_request_items_pages_chunks`, `_post_items`, `_put_items`,
`_patch_items`); `tests/test_write_chunk_limits.py` (`test_a_failed_later_directional_request_raises_after_the_earlier_one_was_sent`
pins the current behaviour; change it with the fix).
