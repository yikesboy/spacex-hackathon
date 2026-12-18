"""Locate KiCad 10 and the interpreter that can import pcbnew.

Environment variables win. Store paths are a fallback so a Nix install works
when the tools are not on PATH. Hashes are not the only lookup.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


def load_local_env() -> None:
    """Fill unset tool variables from the project ``.env``. Existing values win."""
    env_file = Path(__file__).resolve().parents[2] / ".env"
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _first_executable(patterns: list[str]) -> Path | None:
    for pattern in patterns:
        for match in sorted(glob.glob(pattern)):
            path = Path(match)
            if path.is_file() and os.access(path, os.X_OK):
                return path
    return None


def _first_dir(patterns: list[str]) -> Path | None:
    for pattern in patterns:
        for match in sorted(glob.glob(pattern)):
            path = Path(match)
            if path.is_dir():
                return path
    return None


def _java_major(java: Path) -> int:
    proc = subprocess.run(
        [str(java), "-version"],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r'version "(\d+)', proc.stderr + proc.stdout)
    return int(match.group(1)) if match else 0


@lru_cache(maxsize=1)
def java_bin() -> Path | None:
    """Return a Java 25+ binary. Freerouting 2.6 does not start on Java 21."""
    candidates: list[Path] = []
    for key in ("JAVA_BIN", "JAVA"):
        env = os.environ.get(key)
        if env:
            candidates.append(Path(env))
    home = os.environ.get("JAVA_HOME")
    if home:
        candidates.append(Path(home) / "bin" / "java")
    found = shutil.which("java")
    if found:
        candidates.append(Path(found))
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK) and _java_major(path) >= 25:
            return path
    return _first_executable(
        [
            "/nix/store/*jdk-25*/bin/java",
            "/nix/store/*openjdk-25*/bin/java",
        ]
    )


@lru_cache(maxsize=1)
def kicad_cli() -> Path | None:
    env = os.environ.get("KICAD_CLI")
    if env and Path(env).is_file():
        return Path(env)
    found = shutil.which("kicad-cli")
    if found:
        return Path(found)
    return _first_executable(
        [
            "/nix/store/*-kicad-10.*/bin/kicad-cli",
            "/nix/store/*kicad-10*/bin/kicad-cli",
        ]
    )


@lru_cache(maxsize=1)
def symbol_dir() -> Path | None:
    for key in ("KICAD10_SYMBOL_DIR", "KICAD_SYMBOL_DIR"):
        env = os.environ.get(key)
        if env and Path(env).is_dir():
            return Path(env)
    return _first_dir(["/nix/store/*kicad-symbols*/share/kicad/symbols"])


@lru_cache(maxsize=1)
def footprint_dir() -> Path | None:
    for key in ("KICAD10_FOOTPRINT_DIR", "KICAD_FOOTPRINT_DIR"):
        env = os.environ.get(key)
        if env and Path(env).is_dir():
            return Path(env)
    return _first_dir(["/nix/store/*kicad-footprints*/share/kicad/footprints"])


def _imports_pcbnew(python: Path, env: dict[str, str]) -> bool:
    proc = subprocess.run(
        [str(python), "-c", "import pcbnew"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return proc.returncode == 0


def _python_beside(libpython: Path) -> Path | None:
    root = libpython.parent.parent
    for name in ("python3.14", "python3", "python"):
        candidate = root / "bin" / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


@lru_cache(maxsize=1)
def kicad_python() -> tuple[Path, dict[str, str]] | None:
    """Return ``(interpreter, env)`` that can ``import pcbnew``."""
    load_local_env()
    configured = os.environ.get("KICAD_PYTHON")
    if configured and Path(configured).is_file():
        env = os.environ.copy()
        if _imports_pcbnew(Path(configured), env):
            return Path(configured), env
    for base in sorted(glob.glob("/nix/store/*kicad-base-10*")):
        lib = Path(base) / "lib"
        sites = list(lib.glob("python3.*/site-packages"))
        if not sites:
            continue
        site = sites[0]
        shared = next(site.glob("_pcbnew*.so"), None)
        if shared is None:
            continue
        ldd = subprocess.run(["ldd", str(shared)], capture_output=True, text=True, check=False)
        libpython: Path | None = None
        for line in ldd.stdout.splitlines():
            if "libpython" not in line or "=>" not in line:
                continue
            target = line.split("=>", 1)[1].strip().split()[0]
            if target and target != "not":
                libpython = Path(target)
                break
        if libpython is None or not libpython.is_file():
            continue
        python = _python_beside(libpython)
        if python is None:
            continue
        env = os.environ.copy()
        env["PYTHONPATH"] = str(site)
        previous = env.get("LD_LIBRARY_PATH")
        env["LD_LIBRARY_PATH"] = str(lib) if not previous else f"{lib}:{previous}"
        if _imports_pcbnew(python, env):
            return python, env
    return None
