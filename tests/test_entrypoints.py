"""Both the new application entry and the existing module entry remain usable."""

import subprocess
import sys

import pytest


@pytest.mark.parametrize("module", ["app", "minecraft_server_agent"])
def test_cli_entrypoint_help(module: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", module, "--help"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "--api-config" in result.stdout
