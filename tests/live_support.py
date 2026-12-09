"""Shared setup of the live dev tests: where the dev credentials are, whether the live tests run, and the
name prefix of every object a live test creates.

The `dev_api` fixture (`tests/conftest.py`) builds one client from `DEV_CREDENTIALS_DIRECTORY` for the
whole session, so a pytest run fetches at most one OAuth token for the dev tests: the token endpoint
allows 10 fetches per client per 15 minutes. Every live module uses it, `test_type_curves_v2_live.py`
included: the dev tenant answers the Type Curve 2.0 routes (checked 2026-11-22).

Each live module keeps its own `pytestmark` skip condition, built from `live_tests_enabled()` plus the
environment variables it needs. Nothing here touches the network, so every live module collects offline.
"""

import os
from pathlib import Path

from combocurve_api_helper.config import find_native_credentials_directory

# An unzipped ComboCurve credential download for the dev tenant. Never `~/.combocurve` itself: that is
# production.
DEV_CREDENTIALS_DIRECTORY = Path.home() / '.combocurve' / 'dev'

# Every object a live test writes carries this prefix, except a scenario qualifier (see below), so a leaked
# one is recognisable and safe to delete.
FIXTURE_PREFIX = 'API Helper Fixture'

# A scenario qualifier name is at most 16 characters since ComboCurve 48.1 (a longer one is a per-record 400
# inside the 207 envelope; verified live 2026-12-08, dev), so `FIXTURE_PREFIX` does not fit. A fixture
# qualifier is this prefix, a space and 8 hex digits (14 characters).
QUALIFIER_FIXTURE_PREFIX = 'APIHF'

LIVE_TEST_SKIP_REASON = 'requires CC_LIVE_TEST=1 and ~/.combocurve/dev credentials'


def live_tests_enabled() -> bool:
    """True when `CC_LIVE_TEST` is `1` (or `true` / `yes`; `0`, `false` or empty keep the write tests off) and
    the dev credential download is in place. The credential check uses the loader's own lookup, so the skip
    cannot disagree with the loader."""
    return (
        os.environ.get('CC_LIVE_TEST', '').strip().lower() in ('1', 'true', 'yes')
        and find_native_credentials_directory(DEV_CREDENTIALS_DIRECTORY) is not None
    )
