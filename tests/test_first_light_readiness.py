"""Provisioning, pinned Body identity and non-actuating preflight checks."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from huey.apps import first_light as light
from huey.apps import first_light_readiness as readiness
from huey.apps.first_light_journal import FirstLightJournal

REQUEST = "a" * 32


def test_explicit_initialization_is_idempotent_and_role_bound(tmp_path):
    journal = FirstLightJournal(tmp_path / "state.sqlite3", "body")
    assert readiness.journal_health(journal)["status"] == "not_initialized"
    assert not journal.path.exists()
    with pytest.raises(FileNotFoundError):
        journal.claim(REQUEST, "binding", "claimed")
    assert not journal.path.exists()
    identity = journal.initialize()
    assert journal.initialize() == identity
    assert journal.identity(check_integrity=True) == identity
    with pytest.raises(ValueError, match="role"):
        FirstLightJournal(journal.path, "core").initialize()


def test_v2_migration_preserves_records_and_rejects_partial_schema(tmp_path):
    journal = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    old_id = journal.initialize()
    journal.claim(REQUEST, "binding", "claimed")
    # Represent the v2 schema, which had both tables but no journal ID.
    with closing(sqlite3.connect(journal.path)) as db, db:
        db.execute("DROP TABLE first_light_meta")
    new_id = journal.initialize()
    assert new_id != old_id
    assert journal.inspect(REQUEST)["stage"] == "claimed"
    with closing(sqlite3.connect(journal.path)) as db, db:
        db.execute("DROP TABLE first_light_requests")
    with pytest.raises(ValueError, match="complete"):
        journal.initialize()


def test_body_replacement_refuses_old_pinned_id_without_pulse(tmp_path):
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    old_id = body.initialize()
    pulses = []
    cue = light.envelope(
        REQUEST, action="pulse", mode="simulate", body_journal_id=old_id
    )
    result = light.journaled_body(cue, journal=body, pin=None, pause=pulses.append)
    assert result["body_journal_id"] == old_id
    assert pulses == [0.5]
    # Lost state is not silently recreated by the receiving command.
    body.path.unlink()
    with pytest.raises(FileNotFoundError):
        light.journaled_body(cue, journal=body, pin=None, pause=pulses.append)
    assert not body.path.exists()
    # Explicit initialization creates a different identity, so stale Core
    # requests fail before GPIO even if the host and path stay identical.
    replacement_id = body.initialize()
    assert replacement_id != old_id
    with pytest.raises(light.RequestStateError, match="identity mismatch"):
        light.journaled_body(cue, journal=body, pin=None, pause=pulses.append)
    assert pulses == [0.5]
    with pytest.raises(KeyError):
        body.inspect(REQUEST)


def test_core_refuses_wrong_body_identity_in_receipt(tmp_path):
    core = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    core.initialize()
    body_id = body.initialize()
    with pytest.raises(ValueError, match="identity"):
        light.journaled_core(
            light.envelope(REQUEST, text="flash first light"),
            light.mock_walnut,
            lambda _: light.envelope(
                REQUEST, body_journal_id="f" * 32, **light.receipt(True)
            ),
            journal=core,
            destination="body",
            model="mock",
            simulated=True,
            body_journal_id=body_id,
        )
    assert core.inspect(REQUEST)["stage"] == "ready"


def test_journal_health_does_not_change_file(tmp_path):
    journal = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    identity = journal.initialize()
    before = journal.path.read_bytes()
    changed = journal.path.stat().st_mtime_ns
    assert readiness.journal_health(journal) == {"status": "ok", "journal_id": identity}
    assert journal.path.read_bytes() == before
    assert journal.path.stat().st_mtime_ns == changed


def test_model_inventory_never_generates(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def list(self):
            return SimpleNamespace(models=[SimpleNamespace(model="walnut:latest")])

    monkeypatch.setitem(sys.modules, "ollama", SimpleNamespace(Client=Client))
    assert readiness.model_health("walnut", mock=False)["status"] == "installed"
    assert readiness.model_health("absent", mock=False)["status"] == "not_installed"
    assert readiness.model_health(None, mock=True)["status"] == "mock"
    assert (
        calls
        == [{"host": "http://127.0.0.1:11434", "timeout": 5, "trust_env": False}] * 2
    )


def test_gpio_readiness_does_not_open_device(monkeypatch):
    monkeypatch.setattr(readiness.importlib.util, "find_spec", lambda _: object())
    assert readiness.gpio_health(22) == {"status": "package_present", "pin": 22}
    monkeypatch.setattr(readiness.importlib.util, "find_spec", lambda _: None)
    assert readiness.gpio_health(22)["status"] == "package_missing"
    assert readiness.gpio_health(None)["status"] == "simulated"
    assert readiness.gpio_health(0)["status"] == "invalid_pin"


def test_preflight_detects_mode_identity_and_transport_mismatches(tmp_path):
    core = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    core.initialize()
    identity = body.initialize()
    core_state = {
        "journal": readiness.journal_health(core),
        "model": {"status": "mock"},
    }
    body_state = readiness.body_health(body, None)
    assert (
        readiness.readiness_issues(
            core_state, body_state, expected_body_id=identity, expected_mode="simulate"
        )
        == []
    )
    assert readiness.readiness_issues(
        core_state, body_state, expected_body_id="f" * 32, expected_mode="hardware"
    ) == ["body_identity", "body_mode", "body_gpio"]
    assert readiness.readiness_issues(
        core_state,
        {"transport": "unavailable"},
        expected_body_id=identity,
        expected_mode="simulate",
    ) == ["body_transport"]


def test_doctor_cli_across_three_processes(tmp_path):
    """Readiness traverses both SSH boundaries but never claims an action."""
    root = Path(__file__).resolve().parents[1]
    core = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    core.initialize()
    body_id = body.initialize()
    ssh = tmp_path / "ssh"
    ssh.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "assert sys.argv[-1] == 'huey-first-light-v3'\n"
        "role = sys.argv[-2]\n"
        "args = ['core','--pi-host','body','--mock-model','--body-journal-id', "
        "os.environ['BODY_ID']] if role == 'core' else ['body','--simulate']\n"
        "args += ['--journal', os.path.join(os.environ['TEST_DIR'], role + '.sqlite3')]\n"
        "os.execv(sys.executable, [sys.executable, '-m', 'huey.apps.first_light', *args])\n",
        encoding="utf-8",
    )
    ssh.chmod(0o700)
    env = {
        **os.environ,
        "PYTHONPATH": str(root / "src"),
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "TEST_DIR": str(tmp_path),
        "BODY_ID": body_id,
    }
    command = [
        sys.executable,
        "-m",
        "huey.apps.first_light",
        "doctor",
        "--core-host",
        "core",
    ]
    before = (core.path.read_bytes(), body.path.read_bytes())
    result = subprocess.run(
        command, env=env, capture_output=True, timeout=10, check=True
    )
    report = json.loads(result.stdout)
    assert report["status"] == "preflight_passed"
    assert report["actuation_verified"] is False
    assert report["body"]["journal"]["journal_id"] == body_id
    assert (core.path.read_bytes(), body.path.read_bytes()) == before
    bad = subprocess.run(
        command,
        env=env | {"BODY_ID": "f" * 32},
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert bad.returncode == 2
    assert json.loads(bad.stdout)["issues"] == ["body_identity"]
    body.path.unlink()
    missing = subprocess.run(
        command, env=env, capture_output=True, timeout=10, check=False
    )
    assert missing.returncode == 2
    assert json.loads(missing.stdout)["issues"] == ["body_journal", "body_identity"]
    assert not body.path.exists()


def test_doctor_unreachable_core_returns_blocked(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("ssh", 1)

    monkeypatch.setattr(light, "ssh_exchange", unavailable)
    result = light.console_probe("core")
    assert result["status"] == "blocked"
    assert result["issues"] == ["core_transport_or_protocol"]
    assert result["actuation_verified"] is False


def test_core_journal_loss_blocks_before_model_or_transport(tmp_path):
    core = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    identity = body.initialize()
    with pytest.raises(FileNotFoundError):
        light.journaled_core(
            light.envelope(REQUEST, text="flash first light"),
            lambda _: pytest.fail("model called"),
            lambda _: pytest.fail("transport called"),
            journal=core,
            destination="body",
            model="mock",
            simulated=True,
            body_journal_id=identity,
        )
    assert not core.path.exists()


def test_readiness_reports_invalid_and_not_writable_journal(tmp_path, monkeypatch):
    journal = FirstLightJournal(tmp_path / "broken.sqlite3", "core")
    journal.path.write_bytes(b"invalid sqlite database")
    journal.path.chmod(0o600)
    assert readiness.journal_health(journal) == {
        "status": "unreadable_or_invalid",
        "journal_id": None,
    }
    journal.path.unlink()
    identity = journal.initialize()
    monkeypatch.setattr(readiness.os, "access", lambda *_args: False)
    assert readiness.journal_health(journal) == {
        "status": "not_writable",
        "journal_id": identity,
    }


def test_model_missing_or_unreachable_is_reported(monkeypatch):
    monkeypatch.setitem(sys.modules, "ollama", None)
    assert readiness.model_health("walnut", mock=False)["status"] == "client_missing"

    class Client:
        def __init__(self, **_kwargs):
            pass

        def list(self):
            raise TimeoutError

    monkeypatch.setitem(sys.modules, "ollama", SimpleNamespace(Client=Client))
    assert readiness.model_health("walnut", mock=False)["status"] == "unavailable"


def test_probe_rejects_mixed_action():
    with pytest.raises(ValueError):
        light.probe_id(light.envelope(REQUEST, operation="probe", action="pulse"))


def test_correlated_probe_rejects_wrong_id(monkeypatch):
    monkeypatch.setattr(
        light,
        "ssh_exchange",
        lambda *_args, **_kwargs: light.envelope(
            "f" * 32,
            operation="probe",
            status="preflight_passed",
            issues=[],
            core={},
            body={},
            actuation_verified=False,
        ),
    )
    with pytest.raises(ValueError):
        light.console_probe("core")
