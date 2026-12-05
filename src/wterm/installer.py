"""`wterm setup`: put the Node bridge somewhere writable, install its npm packages and a browser.

Why this exists
* A regular `pip install` cannot also run `npm install`, and site-packages is the wrong place for
  node_modules. `wterm setup` copies the bridge sources to %APPDATA%\\wterm\\bridge and installs there.
* Puppeteer normally downloads Chrome from an npm *postinstall script*. Some environments block
  dependency install scripts (npm `ignore-scripts`, policy, newer package-manager defaults). We therefore
  install packages with PUPPETEER_SKIP_DOWNLOAD and fetch the browser in a separate, explicit step that does
  not depend on any lifecycle script.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from wterm.config import app_bridge_dir, bridge_dir_candidates, bridge_has_deps, find_node

BRIDGE_FILES = ("bridge.js", "browser-check.js", "package.json", "package-lock.json", ".npmrc")


def source_bridge_dir() -> Path | None:
    """A folder holding pristine bridge sources (checkout or shipped copy), never the install target."""
    target = app_bridge_dir().resolve()
    for c in bridge_dir_candidates():
        try:
            same = c.resolve() == target
        except OSError:
            continue
        if not same and (c / "bridge.js").is_file():
            return c
    return None


def copy_bridge(src: Path, dest: Path) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in BRIDGE_FILES:
        f = src / name
        if f.is_file():
            shutil.copy2(f, dest / name)
            copied.append(name)
    return copied


def _run(cmd: list[str], cwd: Path, env: dict[str, str]) -> int:
    try:
        return subprocess.run(cmd, cwd=str(cwd), env=env).returncode
    except OSError as exc:
        print(f"wterm: could not run {cmd[0]}: {exc}")
        return -1


def install_deps(dest: Path, npm: str) -> int:
    """npm ci (or install when there is no lockfile). Skips Puppeteer's download: that is a separate step."""
    env = dict(os.environ)
    env["PUPPETEER_SKIP_DOWNLOAD"] = "true"
    verb = "ci" if (dest / "package-lock.json").is_file() else "install"
    return _run([npm, verb, "--no-fund"], dest, env)


def install_browser(dest: Path, npm: str) -> int:
    """Runs `puppeteer browsers install chrome` (package.json script `install-browser`)."""
    env = dict(os.environ)
    env.pop("PUPPETEER_SKIP_DOWNLOAD", None)
    return _run([npm, "run", "install-browser"], dest, env)


@dataclass(slots=True)
class BrowserStatus:
    executable_path: str | None
    exists: bool
    puppeteer_version: str | None = None
    error: str | None = None


def check_browser(bridge_dir: Path) -> BrowserStatus | None:
    """Ask Puppeteer (via browser-check.js) where its Chrome should be. None if it cannot be asked."""
    node = find_node()
    if not node or not bridge_has_deps(bridge_dir) or not (bridge_dir / "browser-check.js").is_file():
        return None
    try:
        proc = subprocess.run([node, "browser-check.js"], cwd=str(bridge_dir), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                return None
            return BrowserStatus(d.get("executablePath"), bool(d.get("exists")), d.get("puppeteer"), d.get("error"))
    return None


def node_major(node: str) -> int | None:
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        return int(out.lstrip("v").split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
