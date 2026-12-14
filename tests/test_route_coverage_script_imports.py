"""`scripts/generate_route_coverage.py` runs without pytest: it imports `tests/route_manifest.py`,
`tests/postman_collection.py` and `tests/http_fakes.py`, and none of them may import pytest at module load. No
network: `--help` exits before the collection is fetched."""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / 'scripts' / 'generate_route_coverage.py'

# `sys.modules['pytest'] = None` makes every `import pytest` raise ImportError.
_RUN_WITHOUT_PYTEST = (
    'import runpy, sys\n'
    "sys.modules['pytest'] = None\n"
    'sys.argv = [sys.argv[1], "--help"]\n'
    "runpy.run_path(sys.argv[0], run_name='__main__')\n"
)


def test_the_route_coverage_script_loads_without_pytest() -> None:
    run = subprocess.run(
        [sys.executable, '-c', _RUN_WITHOUT_PYTEST, str(SCRIPT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert run.returncode == 0, run.stderr
    assert '--check' in run.stdout
