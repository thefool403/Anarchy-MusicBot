"""The command-line entry points that need no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from anarchy_musicbot.cli import main


def test_missing_token_gives_a_clear_message_and_exit_code_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for key in ("ANARCHY_BOT_TOKEN", "DELIVERY"):
        monkeypatch.delenv(key, raising=False)
    assert (
        main(["--env-file", str(tmp_path / "none.env"), "run"]) == 2
    )  # no terminal under pytest: no questions
    assert "ANARCHY_BOT_TOKEN is not set" in capsys.readouterr().err


def test_ngrok_delivery_without_its_secrets_names_what_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    for key in ("ANARCHY_WEBHOOK_SECRET", "NGROK_AUTHTOKEN"):
        monkeypatch.delenv(key, raising=False)
    env = tmp_path / ".env"
    env.write_text("ANARCHY_BOT_TOKEN=anb_x\nDELIVERY=ngrok\n", encoding="utf-8")
    assert main(["--env-file", str(env), "run"]) == 2
    err = capsys.readouterr().err
    assert "ANARCHY_WEBHOOK_SECRET and NGROK_AUTHTOKEN are not set" in err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0 and "anarchy-musicbot" in capsys.readouterr().out


def test_ctrl_c_while_answering_the_questions_stops_quietly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def interrupted(_path: Path) -> list[str]:
        raise KeyboardInterrupt

    monkeypatch.setattr("anarchy_musicbot.cli.ensure_setup", interrupted)
    assert main(["--env-file", str(tmp_path / ".env"), "run"]) == 1
    assert "Stopped" in capsys.readouterr().err
