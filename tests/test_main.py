"""``python main.py``: runs from any folder, and the requirements match the package metadata."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import main as entry

ROOT = Path(__file__).resolve().parent.parent


def test_main_py_runs_from_another_folder(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--version"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0 and "anarchy-musicbot" in done.stdout, done.stderr


def test_requirements_txt_matches_pyproject_dependencies() -> None:
    wanted = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    lines = [
        line.strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert lines == wanted


def test_the_sdk_is_named_as_published_on_pypi() -> None:
    wanted = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    assert re.match(r"AnarchyBots\[", wanted[0])


def test_missing_packages_are_reported_with_the_install_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(entry, "_installed", lambda module: module != "pyngrok")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit) as stop:
        entry.ensure_dependencies()
    out = capsys.readouterr().out
    assert stop.value.code == 1 and "pyngrok" in out and "pip install -r" in out and "requirements.txt" in out


def test_nothing_happens_when_everything_is_installed() -> None:
    entry.ensure_dependencies()


def test_no_docker_files_are_left() -> None:
    assert not any((ROOT / name).exists() for name in ("Dockerfile", "docker-compose.yml", ".dockerignore"))
