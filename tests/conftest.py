import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

_NEEDED = {"textual": "textual", "pytest_asyncio": "pytest-asyncio", "pytest_timeout": "pytest-timeout"}


def _fix_hint() -> str:
    if os.name == "nt":
        return (
            "    py -m venv .venv\n"
            "    .\\.venv\\Scripts\\python.exe -m pip install -e \".[dev]\"\n"
            "    .\\.venv\\Scripts\\python.exe -m pytest\n"
            "(calling the venv's python.exe directly avoids PowerShell execution-policy problems with Activate.ps1)"
        )
    return (
        "    python3 -m venv .venv\n"
        "    .venv/bin/python -m pip install -e \".[dev]\"\n"
        "    .venv/bin/python -m pytest"
    )


def pytest_configure(config):
    missing = [pkg for mod, pkg in _NEEDED.items() if importlib.util.find_spec(mod) is None]
    if missing:
        pytest.exit(
            "\nWTerm's tests need its development dependencies, but this Python is missing: "
            f"{', '.join(missing)}\n  interpreter: {sys.executable}\n"
            "You are probably running a global 'pytest' instead of the project's virtual environment.\n"
            "From the project folder run:\n" + _fix_hint() + "\n",
            returncode=4,
        )


def pytest_report_header(config):
    lines = [f"python: {sys.version.split()[0]} ({sys.executable})"]
    try:
        import wterm

        lines.append(f"wterm {wterm.__version__} imported from {Path(wterm.__file__).resolve().parent}")
    except ImportError as exc:  # pragma: no cover - diagnostic only
        lines.append(f"wterm: NOT IMPORTABLE ({exc})")
    lines.append(f"node: {shutil.which('node') or 'not found (integration tests will be skipped)'}")
    return lines


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Never touch the real WTerm directory (or any real session) from tests."""
    monkeypatch.setenv("WTERM_HOME", str(tmp_path / "wterm-home"))
    monkeypatch.delenv("WTERM_BROWSER_PATH", raising=False)
    monkeypatch.delenv("WTERM_BRIDGE_DIR", raising=False)
    return tmp_path / "wterm-home"
