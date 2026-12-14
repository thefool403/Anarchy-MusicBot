"""First-run questions, the saved .env file, and the new delivery settings."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from anarchy_musicbot.config import ConfigError, load_settings
from anarchy_musicbot.wizard import ensure_setup, save_env


def script(*answers: str) -> Callable[[str], str]:
    queue = list(answers)

    def reply(_prompt: str) -> str:
        return queue.pop(0)

    return reply


def ask_all(
    env_file: Path, *, typed: tuple[str, ...], secrets: tuple[str, ...], environ: dict[str, str] | None = None
) -> tuple[list[str], list[str]]:
    said: list[str] = []
    saved = ensure_setup(
        env_file,
        interactive=True,
        ask=script(*typed),
        ask_secret=script(*secrets),
        say=said.append,
        environ=environ or {},
    )
    return saved, said


def test_first_run_asks_for_token_and_the_ngrok_secrets_then_saves_them(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    saved, said = ask_all(env, typed=("",), secrets=("ngrok_tok", "hook_secret", "anb_tok"))
    assert saved == ["DELIVERY", "NGROK_AUTHTOKEN", "ANARCHY_WEBHOOK_SECRET", "ANARCHY_BOT_TOKEN"]
    settings = load_settings({**_values(env)})
    assert (settings.token, settings.delivery) == ("anb_tok", "ngrok")
    assert (settings.webhook_secret, settings.ngrok_token) == ("hook_secret", "ngrok_tok")
    assert "anb_tok" not in "\n".join(said) and "ngrok_tok" not in "\n".join(said)


def test_choosing_polling_asks_for_no_ngrok_secrets(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    saved, _ = ask_all(env, typed=("2",), secrets=("anb_tok",))
    assert saved == ["DELIVERY", "ANARCHY_BOT_TOKEN"]
    assert load_settings(_values(env)).delivery == "polling"


def test_nothing_is_asked_when_everything_is_already_set(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "ANARCHY_BOT_TOKEN=anb_a\nDELIVERY=ngrok\nANARCHY_WEBHOOK_SECRET=s\nNGROK_AUTHTOKEN=t\n",
        encoding="utf-8",
    )
    assert ask_all(env, typed=(), secrets=())[0] == []


def test_real_environment_values_are_used_and_not_copied_into_the_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    environ = {"ANARCHY_BOT_TOKEN": "anb_env", "DELIVERY": "polling"}
    assert ask_all(env, typed=(), secrets=(), environ=environ)[0] == []
    assert not env.exists()


def test_the_example_file_token_counts_as_not_set(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("ANARCHY_BOT_TOKEN=anb_replace_me\nDELIVERY=polling\nUI_MODE=embed\n", encoding="utf-8")
    saved, _ = ask_all(env, typed=(), secrets=("anb_real",))
    assert saved == ["ANARCHY_BOT_TOKEN"]
    text = env.read_text(encoding="utf-8")
    assert "ANARCHY_BOT_TOKEN=anb_real" in text and "anb_replace_me" not in text and "UI_MODE=embed" in text


def test_an_empty_answer_three_times_gives_up_without_saving(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    saved, _ = ask_all(env, typed=("2",), secrets=("", " ", ""))
    assert saved == ["DELIVERY"]
    with pytest.raises(ConfigError, match="ANARCHY_BOT_TOKEN is not set"):
        load_settings(_values(env))


def test_no_questions_when_not_on_a_terminal(tmp_path: Path) -> None:
    def boom(_prompt: str) -> str:
        raise AssertionError("must not ask")

    assert ensure_setup(tmp_path / ".env", interactive=False, ask=boom, ask_secret=boom) == []


def test_save_env_keeps_comments_and_other_keys_and_replaces_in_place(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# mine\nexport A=1\nB=2\n# C=old comment\n", encoding="utf-8")
    save_env(env, {"A": "9", "C": "3"})
    assert env.read_text(encoding="utf-8").splitlines() == ["# mine", "A=9", "B=2", "# C=old comment", "C=3"]


def test_delivery_defaults_to_polling_and_rejects_nonsense() -> None:
    assert load_settings({"ANARCHY_BOT_TOKEN": "anb_x"}).delivery == "polling"
    with pytest.raises(ConfigError, match="DELIVERY must be ngrok or polling"):
        load_settings({"ANARCHY_BOT_TOKEN": "anb_x", "DELIVERY": "carrier-pigeon"})


def test_ngrok_options_are_read_and_the_port_is_checked() -> None:
    base = {
        "ANARCHY_BOT_TOKEN": "anb_x",
        "DELIVERY": "ngrok",
        "ANARCHY_WEBHOOK_SECRET": "s",
        "NGROK_AUTHTOKEN": "t",
    }
    settings = load_settings(
        {**base, "NGROK_DOMAIN": "me.ngrok-free.app", "NGROK_REGION": "EU", "WEBHOOK_PORT": "9000"}
    )
    assert (settings.ngrok_domain, settings.ngrok_region, settings.port) == ("me.ngrok-free.app", "eu", 9000)
    with pytest.raises(ConfigError, match="WEBHOOK_PORT"):
        load_settings({**base, "WEBHOOK_PORT": "70000"})


def test_secrets_stay_out_of_the_settings_repr() -> None:
    env = {
        "ANARCHY_BOT_TOKEN": "anb_x",
        "DELIVERY": "ngrok",
        "ANARCHY_WEBHOOK_SECRET": "sec123",
        "NGROK_AUTHTOKEN": "tok456",
    }
    text = repr(load_settings(env))
    assert not any(secret in text for secret in ("anb_x", "sec123", "tok456"))


def _values(env_file: Path) -> dict[str, str]:
    from anarchy_musicbot.config import read_env_file

    return read_env_file(env_file)


def test_a_null_stdin_is_not_a_terminal_even_on_windows() -> None:
    """Windows reports NUL as a tty; a service started that way must not wait for typed answers."""
    import subprocess
    import sys

    root = Path(__file__).resolve().parent.parent
    done = subprocess.run(
        [sys.executable, "-c", "from anarchy_musicbot.wizard import is_interactive; print(is_interactive())"],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.stdout.strip() == "False", done.stderr
