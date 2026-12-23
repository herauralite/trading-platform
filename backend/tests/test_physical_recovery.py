"""Disposable PG18 recovery drill. No mounted volumes, host ports or forwarded settings."""
import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(
    os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("GITHUB_JOB") != "pytest-postgres",
    reason="isolated Docker drill runs only in the hosted PostgreSQL integration job",
)
def test_pg18_named_point_recovery():
    script = Path(__file__).with_name("synthetic_recovery.sh").read_text()
    subprocess.run(
        ["docker", "run", "--rm", "-i", "--network=none", "--user=postgres",
         "--cap-drop=ALL", "--security-opt=no-new-privileges", "--entrypoint=bash",
         "postgres:18", "-seu"],
        input=script, text=True, check=True, timeout=180,
    )
