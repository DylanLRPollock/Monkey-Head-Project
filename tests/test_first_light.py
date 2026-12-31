"""Proof-loop checks; no network, model download or actual GPIO is needed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

from huey.apps import first_light


@pytest.mark.parametrize(
    "raw",
    [
        b"null",
        b"[]",
        b'{"action":"none","action":"pulse"}',
        b" " * (first_light.MAX_MESSAGE_BYTES + 1),
    ],
)
def test_rejects_invalid_wire_message(raw):
    with pytest.raises(ValueError):
        first_light.decode_message(raw)


@pytest.mark.parametrize(
    "raw",
    [
        '{"action":"toggle"}',
        '{"action":"pulse","pin":17}',
        '{"action":"pulse","seconds":99}',
        '{"action":true}',
        '{"action":[]}',
        "pulse",
    ],
)
def test_core_does_not_dispatch_invalid_model_output(raw):
    with pytest.raises(ValueError):
        first_light.core_request(
            {"text": "flash first light"},
            lambda _: raw,
            lambda _: pytest.fail("invalid action reached Body"),
        )


def test_core_skips_other_requests():
    assert first_light.core_request(
        {"text": "hello"},
        first_light.mock_walnut,
        lambda _: pytest.fail("unrelated request reached Body"),
    ) == {"action": "none", "status": "skipped"}


def test_core_rejects_arbitrary_fields_from_console():
    with pytest.raises(ValueError):
        first_light.core_request(
            {"text": "flash first light", "pin": 17},
            lambda _: pytest.fail("invalid console input reached model"),
            lambda _: pytest.fail("invalid console input reached Body"),
        )


@pytest.mark.parametrize(
    "ack",
    [
        {},
        {"action": "pulse", "status": "complete"},
        {"action": "pulse", "status": "complete", "simulated": "false"},
    ],
)
def test_core_requires_valid_body_receipt(ack):
    with pytest.raises(ValueError):
        first_light.core_request(
            {"text": "flash first light"},
            first_light.mock_walnut,
            lambda _: ack,
        )


class FakeOutput:
    instances: ClassVar[list[FakeOutput]] = []

    def __init__(self, pin):
        self.pin = pin
        self.history = []
        self.instances.append(self)

    def on(self):
        self.history.append("on")

    def off(self):
        self.history.append("off")

    def close(self):
        self.history.append("close")


@pytest.fixture
def gpio(monkeypatch):
    FakeOutput.instances.clear()
    monkeypatch.setitem(
        sys.modules, "gpiozero", SimpleNamespace(DigitalOutputDevice=FakeOutput)
    )
    return FakeOutput.instances


def test_fixed_real_driver_pulse(gpio):
    durations = []
    result = first_light.body_request(
        {"action": "pulse"}, pin=22, pause=durations.append
    )
    assert result == first_light.receipt(False)
    assert durations == [0.5]
    assert gpio[0].pin == 22
    assert gpio[0].history == ["off", "on", "off", "close"]


def test_driver_is_off_and_closed_on_interrupt(gpio):
    def interrupted(_seconds):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        first_light.body_request({"action": "pulse"}, pin=22, pause=interrupted)
    assert gpio[0].history == ["off", "on", "off", "close"]


@pytest.mark.parametrize(
    "message,pin",
    [
        ({"action": "pulse", "pin": 5}, 22),
        ({"action": "on"}, 22),
        ({"action": "pulse"}, 0),
    ],
)
def test_body_refuses_invalid_command_before_gpio(gpio, message, pin):
    with pytest.raises(ValueError):
        first_light.body_request(message, pin=pin)
    assert gpio == []


def test_ollama_uses_local_model_and_schema(monkeypatch):
    requested = {}

    class Client:
        def __init__(self, **kwargs):
            requested["client"] = kwargs

        def generate(self, **kwargs):
            requested["generation"] = kwargs
            return SimpleNamespace(
                response='{"action":"pulse"}', done=True, done_reason="stop"
            )

    monkeypatch.setitem(sys.modules, "ollama", SimpleNamespace(Client=Client))
    assert (
        first_light.model_action(first_light.ollama_walnut("flash", "walnut"))
        == "pulse"
    )
    assert requested["client"] == {
        "host": "http://127.0.0.1:11434",
        "timeout": 45,
        "trust_env": False,
    }
    assert requested["generation"]["model"] == "walnut"
    assert requested["generation"]["format"] == first_light.ACTION_SCHEMA
    assert requested["generation"]["prompt"] == "flash"


def test_ssh_fixed_command_non_shell(monkeypatch):
    def fake_run(argv, **kwargs):
        assert argv[0] == "ssh"
        assert argv[-3:] == ["--", "body", first_light.SSH_COMMAND]
        assert kwargs["input"] == b'{"action": "pulse"}'
        assert kwargs["check"] is True
        assert not kwargs.get("shell", False)
        return SimpleNamespace(
            stdout=first_light.encode_message(first_light.receipt(True))
        )

    monkeypatch.setattr(first_light.subprocess, "run", fake_run)
    assert first_light.ssh_exchange(
        "body", {"action": "pulse"}, timeout=15
    ) == first_light.receipt(True)
    with pytest.raises(ValueError):
        first_light.ssh_exchange("-oProxyCommand=bad", {}, timeout=15)


def run_cli(*args, env=None, message=None):
    root = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "PYTHONPATH": str(root / "src")}
    if env:
        environment.update(env)
    return subprocess.run(
        [sys.executable, "-m", "huey.apps.first_light", *args],
        input=message,
        capture_output=True,
        env=environment,
        timeout=10,
        check=False,
    )


def test_demo_cli():
    result = run_cli("demo", "flash first light")
    assert result.returncode == 0
    response = json.loads(result.stdout)
    assert first_light.validate_result(response, response["request_id"], simulated=True)


def test_body_cli_invalid_message_has_no_success_receipt():
    result = run_cli("body", "--simulate", message=b'{"action":"on"}')
    assert result.returncode != 0
    assert not result.stdout


def test_console_core_body_cli_round_trip(tmp_path):
    # Replace only transport with a local fake ssh executable; each role still
    # runs as a separate process through the actual operator-facing CLI.
    from huey.apps.first_light_journal import FirstLightJournal

    FirstLightJournal(tmp_path / "core.sqlite3", "core").initialize()
    body_id = FirstLightJournal(tmp_path / "body.sqlite3", "body").initialize()
    ssh = tmp_path / "ssh"
    ssh.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "assert sys.argv[-1] == 'huey-first-light-v3'\n"
        "role = sys.argv[-2]\n"
        "args = ['core', '--pi-host', 'body', '--mock-model'] if role == 'core' "
        "else ['body', '--simulate']\n"
        "if role == 'core': args += ['--body-journal-id', os.environ['BODY_ID']]\n"
        "args += ['--journal', os.path.join(os.environ['FIRST_LIGHT_TEST_DIR'], "
        "role + '.sqlite3')]\n"
        "os.execv(sys.executable, [sys.executable, '-m', 'huey.apps.first_light', *args])\n",
        encoding="utf-8",
    )
    ssh.chmod(0o700)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FIRST_LIGHT_TEST_DIR": str(tmp_path),
        "BODY_ID": body_id,
    }
    result = run_cli("console", "--core-host", "core", "flash first light", env=env)
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    assert first_light.validate_result(response, response["request_id"], simulated=True)
    skipped = run_cli("console", "--core-host", "core", "hello", env=env)
    assert skipped.returncode == 0, skipped.stderr
    response = json.loads(skipped.stdout)
    assert response == first_light.envelope(
        response["request_id"], action="none", status="skipped"
    )


def test_transport_failure_has_no_success_receipt(tmp_path):
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    ssh.chmod(0o700)
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    result = run_cli("console", "--core-host", "core", "flash first light", env=env)
    assert result.returncode != 0
    assert not result.stdout
