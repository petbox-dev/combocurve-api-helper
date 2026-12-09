# Inventory routes are unverified live

Severity: low
Opened: 2026-12-08

## What happens now

`proposed_wells.py`, `inventory_plans.py` and `inventory_scenarios.py` wrap the 40 inventory operations of
ComboCurve release 48.1. They follow the Postman collection and the C# SDK docs (read 2026-12-08). Only the
list and HEAD count calls were exercised live.

## Evidence (2026-12-08)

- Dev tenant: every inventory route answers 404 `NotFoundError` (list, count, plans, in every dev project).
- Production tenant (read-only probe): the proposed-well, inventory-plan and inventory-scenario list and
  count calls answer 200 in every project, and every one is empty. No by-id read was possible.
- The maintainer decided not to write throwaway inventory objects to production (2026-12-08).

## What is unverified

- By-id reads, the scenario sub-resources (plans, econ-model, model and lookup-table assignments,
  qualifiers) and every write: proposed-well and plan POST/PUT/PATCH/DELETE, `promote-wells` and its job,
  scenario create/update/delete and the assignment writes.
- The page sizes (`GET_LIMIT = 1000` for proposed wells; no `take` on plans) and the write caps
  (proposed wells 1,000, plans 500, promote 1,000, scenarios 10, assignments 500, qualifier delete names 20),
  all from the C# SDK docs.
- The JSON key order of each list (lists are returned unsorted for that reason).

## What would unblock it

Either the dev tenant serving the inventory routes (then write live tests that create and delete
`API Helper Fixture` objects, like `test_assignments_live.py`), or a real inventory plan on production that
the read-only by-id and sub-resource calls can use.

## Files

`src/combocurve_api_helper/proposed_wells.py`, `src/combocurve_api_helper/inventory_plans.py`,
`src/combocurve_api_helper/inventory_scenarios.py`, `tests/test_proposed_wells.py`,
`tests/test_inventory_plans.py`, `tests/test_inventory_scenarios.py`
