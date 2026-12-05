"""Guards for packaging / reproducibility problems that only show up on a fresh machine."""
import ast
import json
import re
import sys
import tomllib
from pathlib import Path

import wterm

ROOT = Path(__file__).resolve().parents[1]
PY = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
PROJECT = PY["project"]


def _names(specs):
    return {re.split(r"[<>=!~;\[ ]", s, maxsplit=1)[0].strip().lower().replace("_", "-") for s in specs}


def test_license_uses_spdx_string_not_the_deprecated_table():
    assert isinstance(PROJECT["license"], str), "license = { text = ... } is deprecated (PEP 639); use an SPDX string"
    assert PROJECT["license-files"] == ["LICENSE"] and (ROOT / "LICENSE").is_file()
    setuptools_req = next(r for r in PY["build-system"]["requires"] if r.startswith("setuptools"))
    assert int(re.search(r">=\s*(\d+)", setuptools_req).group(1)) >= 77       # first release with PEP 639 support
    assert not any(c.startswith("License ::") for c in PROJECT.get("classifiers", []))   # redundant/deprecated with SPDX


def test_dev_extra_declares_everything_the_tests_need():
    dev = _names(PROJECT["optional-dependencies"]["dev"])
    assert {"pytest", "pytest-asyncio", "pytest-timeout"} <= dev


def test_required_plugins_are_all_installable_from_the_dev_extra():
    dev = _names(PROJECT["optional-dependencies"]["dev"])
    required = _names(PY["tool"]["pytest"]["ini_options"]["required_plugins"].split())
    assert required <= dev


def test_tests_only_import_declared_dependencies():
    declared = _names(PROJECT["dependencies"]) | _names(PROJECT["optional-dependencies"]["dev"])
    allowed = {"wterm", "tests", "pytest", "pytest_asyncio", "textual", "rich"}   # rich ships with textual
    found = set()
    for f in (ROOT / "tests").glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    third_party = {m for m in found if m not in sys.stdlib_module_names and m not in {"fcntl", "termios", "pty"}}
    assert third_party <= allowed, f"tests import undeclared packages: {sorted(third_party - allowed)}"
    assert {"textual", "pytest"} <= declared | {"pytest"}


def test_version_has_a_single_source_of_truth():
    assert PROJECT["version"] == wterm.__version__


def test_every_python_package_is_listed_for_the_wheel():
    """With an explicit package list a forgotten sub-package would import fine in an editable install and
    then fail with ModuleNotFoundError in a regular install."""
    src = ROOT / "src"
    on_disk = {".".join(p.parent.relative_to(src).parts) for p in (src / "wterm").rglob("__init__.py")}
    listed = set(PY["tool"]["setuptools"]["packages"]) - {"wterm.bridge_js"}
    assert listed == on_disk


def test_bridge_sources_are_mapped_into_the_package_and_exist():
    assert PY["tool"]["setuptools"]["package-dir"]["wterm.bridge_js"] == "whatsapp"
    assert (ROOT / "whatsapp" / "__init__.py").is_file()
    for name in PY["tool"]["setuptools"]["package-data"]["wterm.bridge_js"]:
        assert (ROOT / "whatsapp" / name).is_file(), name
    assert "node_modules" not in json.dumps(PY["tool"]["setuptools"])


def test_package_json_scripts_engine_and_pinned_lock_agree():
    pj = json.loads((ROOT / "whatsapp" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "whatsapp" / "package-lock.json").read_text(encoding="utf-8"))
    assert {"install-browser", "check-browser"} <= set(pj["scripts"])
    assert pj["scripts"]["install-browser"] == "puppeteer browsers install chrome"
    assert pj["engines"]["node"].startswith(">=18")
    for dep, wanted in pj["dependencies"].items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", wanted), f"{dep} must be pinned exactly (it is an unofficial API)"
        assert lock["packages"][f"node_modules/{dep}"]["version"] == wanted


def test_npmrc_omits_unused_optional_dependencies():
    rc = (ROOT / "whatsapp" / ".npmrc").read_text(encoding="utf-8")
    assert re.search(r"^omit=optional$", rc, re.M)


def test_localauth_does_not_need_the_omitted_optional_packages():
    """The justification for omit=optional: WTerm uses LocalAuth, never RemoteAuth."""
    js = (ROOT / "whatsapp" / "bridge.js").read_text(encoding="utf-8")
    assert "LocalAuth" in js and "RemoteAuth" not in js


def test_gitignore_protects_secrets_and_build_output():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for needed in ("node_modules/", ".wwebjs_auth/", ".wterm-session/", "session/", "config.ini", ".venv/"):
        assert needed in lines


def test_sdist_manifest_never_ships_node_modules():
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "prune whatsapp/node_modules" in manifest


def test_powershell_scripts_are_ascii_only():
    """Windows PowerShell 5.1 reads BOM-less .ps1 files as ANSI, so any non-ASCII byte can corrupt a script."""
    for f in (ROOT / "scripts").glob("*.ps1"):
        f.read_bytes().decode("ascii")
