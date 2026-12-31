"""Versioned protocol and durable retry/failure behavior, without hardware."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from huey.apps import first_light as light
from huey.apps.first_light_journal import FirstLightJournal, fingerprint

REQUEST = "a" * 32
SECOND = "b" * 32


@pytest.fixture
def nodes(tmp_path):
    core = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    core.initialize()
    body.initialize()
    return core, body


def cue(body, request_id=REQUEST, mode="simulate"):
    return light.envelope(
        request_id, action="pulse", mode=mode, body_journal_id=body.identity()
    )


def request(text="flash first light", request_id=REQUEST):
    return light.envelope(request_id, text=text)


def core_call(journal, send, message=None, decide=light.mock_walnut, **overrides):
    kwargs = {
        "journal": journal,
        "destination": "body",
        "model": "mock",
        "simulated": True,
        "body_journal_id": FirstLightJournal(
            journal.path.with_name("body.sqlite3"), "body"
        ).identity(),
    } | overrides
    return light.journaled_core(
        request() if message is None else message, decide, send, **kwargs
    )


def test_retry_after_lost_acknowledgment_uses_original_decision_and_body_receipt(nodes):
    core, body = nodes
    pulses = []
    decisions = []

    def decide(text):
        decisions.append(text)
        return light.mock_walnut(text)

    def drop_receipt(message):
        light.journaled_body(message, journal=body, pin=None, pause=pulses.append)
        raise TimeoutError("reply lost")

    with pytest.raises(TimeoutError):
        core_call(core, drop_receipt, decide=decide)

    assert core.inspect(REQUEST)["stage"] == "ready"
    assert body.inspect(REQUEST)["stage"] == "complete"
    assert pulses == [0.5]

    # Reopen the database to simulate a restart between attempts.
    body = FirstLightJournal(body.path, "body")
    core = FirstLightJournal(core.path, "core")
    response = core_call(
        core,
        lambda message: light.journaled_body(
            message, journal=body, pin=None, pause=pulses.append
        ),
        decide=decide,
    )
    assert response == light.envelope(
        REQUEST, body_journal_id=body.identity(), **light.receipt(True)
    )
    assert decisions == ["flash first light"]
    assert pulses == [0.5]
    assert core.inspect(REQUEST)["stage"] == "complete"

    # Once Core has a receipt, it no longer contacts Body at all.
    assert (
        core_call(core, lambda _: pytest.fail("unexpected dispatch"), decide=decide)
        == response
    )
    assert len(decisions) == 1
    assert [e["stage"] for e in core.inspect(REQUEST)["history"]] == [
        "deciding",
        "ready",
        "complete",
    ]
    assert [e["stage"] for e in body.inspect(REQUEST)["history"]] == [
        "claimed",
        "complete",
    ]


def test_body_claim_survives_crash_and_refuses_reexecution(nodes):
    _, body = nodes
    # A process could die after durable claim, with no known result.
    body.claim(
        REQUEST,
        fingerprint({"action": "pulse", "mode": "simulate", "pin": None}),
        "claimed",
    )
    reopened = FirstLightJournal(body.path, "body")
    with pytest.raises(light.RequestStateError, match="No replay"):
        light.journaled_body(
            cue(body),
            journal=reopened,
            pin=None,
            pause=lambda _: pytest.fail("duplicate pulse"),
        )
    assert reopened.inspect(REQUEST)["stage"] == "claimed"


def test_body_failed_pulse_is_uncertain_and_never_retried(nodes):
    _, body = nodes

    def interrupt(_):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        light.journaled_body(cue(body), journal=body, pin=None, pause=interrupt)
    assert body.inspect(REQUEST)["stage"] == "uncertain"
    with pytest.raises(light.RequestStateError):
        light.journaled_body(
            cue(body), journal=body, pin=None, pause=lambda _: pytest.fail("replay")
        )


def test_concurrent_body_requests_cannot_overlap(nodes):
    _, body = nodes
    started = Event()
    release = Event()

    def pause(_seconds):
        started.set()
        assert release.wait(5)

    with ThreadPoolExecutor(max_workers=1) as executor:
        task = executor.submit(
            light.journaled_body, cue(body), journal=body, pin=None, pause=pause
        )
        try:
            assert started.wait(5)
            with pytest.raises(BlockingIOError):
                light.journaled_body(
                    cue(body, SECOND),
                    journal=body,
                    pin=None,
                    pause=lambda _: pytest.fail("overlap"),
                )
            with pytest.raises(BlockingIOError):
                light.journaled_body(
                    cue(body),
                    journal=body,
                    pin=None,
                    pause=lambda _: pytest.fail("overlap"),
                )
        finally:
            release.set()
        assert task.result(timeout=5)["status"] == "complete"
    with pytest.raises(KeyError):
        body.inspect(SECOND)
    assert (
        light.journaled_body(
            cue(body, SECOND), journal=body, pin=None, pause=lambda _: None
        )["status"]
        == "complete"
    )


def test_request_identity_binds_prompt_and_target(nodes):
    core, body = nodes
    original = core_call(
        core,
        lambda message: light.journaled_body(
            message, journal=body, pin=None, pause=lambda _: None
        ),
    )
    assert original["simulated"] is True
    for changes in [
        {"message": request("something else")},
        {"destination": "other"},
        {"model": "other"},
        {"simulated": False},
    ]:
        with pytest.raises(ValueError, match="already bound"):
            core_call(core, lambda _: pytest.fail("mismatch dispatched"), **changes)
    # A simulated request ID cannot be re-used for live hardware.
    with pytest.raises(ValueError, match="already bound"):
        light.journaled_body(
            cue(body, mode="hardware"),
            journal=body,
            pin=22,
            pause=lambda _: pytest.fail("mode replay"),
        )


def test_mode_mismatch_fails_before_claim(nodes):
    _, body = nodes
    with pytest.raises(ValueError, match="configured mode"):
        light.journaled_body(cue(body), journal=body, pin=22)
    with pytest.raises(KeyError):
        body.inspect(REQUEST)


@pytest.mark.parametrize(
    "message",
    [
        {"action": "pulse"},
        {"version": 1, "request_id": REQUEST, "action": "pulse", "mode": "simulate"},
        {"version": 3.0, "request_id": REQUEST, "action": "pulse", "mode": "simulate"},
        {"version": 2, "request_id": "bad", "action": "pulse", "mode": "simulate"},
        light.envelope(REQUEST, action="pulse", mode="simulate", pin=22),
    ],
)
def test_body_rejects_bad_protocol_without_claim(nodes, message):
    _, body = nodes
    with pytest.raises(ValueError):
        light.journaled_body(message, journal=body, pin=None)
    with pytest.raises(KeyError):
        body.inspect(REQUEST)


@pytest.mark.parametrize(
    "reply",
    [
        light.envelope(SECOND, **light.receipt(True)),
        light.envelope(REQUEST, **light.receipt(False)),
        light.envelope(REQUEST, action="none", status="skipped"),
        light.receipt(True),
    ],
)
def test_invalid_receipt_cannot_complete_core(nodes, reply):
    core, body = nodes
    if reply.get("action") == "pulse" and "version" in reply:
        reply = {**reply, "body_journal_id": body.identity()}
    with pytest.raises(ValueError):
        core_call(core, lambda _: reply)
    assert core.inspect(REQUEST)["stage"] == "ready"


def test_skipped_and_failed_decisions_are_durable(nodes):
    core, _ = nodes
    skipped = core_call(
        core, lambda _: pytest.fail("skip dispatched"), message=request("hello")
    )
    assert skipped["status"] == "skipped"
    assert core.inspect(REQUEST)["stage"] == "skipped"
    with pytest.raises(ValueError):
        core_call(
            core,
            lambda _: pytest.fail("invalid dispatched"),
            message=request(request_id=SECOND),
            decide=lambda _: "wrong",
        )
    assert core.inspect(SECOND)["stage"] == "decision_failed"
    with pytest.raises(light.RequestStateError):
        core_call(
            core,
            lambda _: pytest.fail("failed dispatched"),
            message=request(request_id=SECOND),
            decide=lambda _: pytest.fail("re-decided"),
        )


def test_read_only_status_and_private_files(nodes):
    core, body = nodes
    with pytest.raises(KeyError):
        core.inspect(REQUEST)
    text = "a private test phrase"
    core_call(core, lambda _: pytest.fail("skip"), message=request(text))
    record = core.inspect(REQUEST)
    assert record["role"] == "core"
    assert record["stage"] == "skipped"
    assert record["context"] == {
        "destination": "body",
        "model": "mock",
        "simulated": True,
        "body_journal_id": body.identity(),
    }
    assert text.encode() not in core.path.read_bytes()
    assert core.path.stat().st_mode & 0o777 == 0o600
    assert "fingerprint" not in record


def test_journal_rejects_world_readable_file(tmp_path):
    path = tmp_path / "journal.sqlite3"
    path.touch()
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        FirstLightJournal(path, "body").claim(REQUEST, "binding", "claimed")


def test_cli_retry_after_drop_across_processes(tmp_path):
    """Use the actual CLI for both hops, replacing only SSH's transport."""
    root = Path(__file__).resolve().parents[1]
    FirstLightJournal(tmp_path / "core.sqlite3", "core").initialize()
    body_id = FirstLightJournal(tmp_path / "body.sqlite3", "body").initialize()
    ssh = tmp_path / "ssh"
    ssh.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys\n"
        "assert sys.argv[-1] == 'huey-first-light-v3'\n"
        "role = sys.argv[-2]\n"
        "args = ['core','--pi-host','body','--mock-model'] if role == 'core' "
        "else ['body','--simulate']\n"
        "if role == 'core': args += ['--body-journal-id', os.environ['BODY_ID']]\n"
        "args += ['--journal', os.path.join(os.environ['TEST_DIR'], role + '.sqlite3')]\n"
        "cmd = [sys.executable, '-m', 'huey.apps.first_light', *args]\n"
        "result = subprocess.run(cmd, input=sys.stdin.buffer.read(), capture_output=True)\n"
        "if role == 'body' and os.environ.get('DROP_REPLY') == '1': sys.exit(1)\n"
        "sys.stdout.buffer.write(result.stdout)\n"
        "sys.stderr.buffer.write(result.stderr)\n"
        "sys.exit(result.returncode)\n",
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
    args = [
        sys.executable,
        "-m",
        "huey.apps.first_light",
        "console",
        "--core-host",
        "core",
        "--request-id",
        REQUEST,
        "flash first light",
    ]
    first = subprocess.run(
        args,
        env=env | {"DROP_REPLY": "1"},
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert first.returncode != 0
    assert REQUEST.encode() in first.stderr
    assert not first.stdout
    retry = subprocess.run(args, env=env, capture_output=True, timeout=10, check=False)
    assert retry.returncode == 0, retry.stderr
    assert json.loads(retry.stdout) == light.envelope(
        REQUEST, body_journal_id=body_id, **light.receipt(True)
    )
    status = subprocess.run(
        [
            sys.executable,
            "-m",
            "huey.apps.first_light",
            "status",
            "body",
            REQUEST,
            "--journal",
            str(tmp_path / "body.sqlite3"),
        ],
        env=env,
        capture_output=True,
        timeout=10,
        check=True,
    )
    assert [event["stage"] for event in json.loads(status.stdout)["history"]] == [
        "claimed",
        "complete",
    ]


def test_replayed_hardware_receipt_does_not_reopen_gpio(nodes, monkeypatch):
    from types import SimpleNamespace

    _, body = nodes
    actions = []

    class Device:
        def __init__(self, pin):
            actions.append(("setup", pin))

        def on(self):
            actions.append("on")

        def off(self):
            actions.append("off")

        def close(self):
            actions.append("close")

    monkeypatch.setitem(
        sys.modules, "gpiozero", SimpleNamespace(DigitalOutputDevice=Device)
    )
    first = light.journaled_body(
        cue(body, mode="hardware"), journal=body, pin=22, pause=lambda _: None
    )
    reopened = FirstLightJournal(body.path, "body")
    duplicate = light.journaled_body(
        cue(body, mode="hardware"),
        journal=reopened,
        pin=22,
        pause=lambda _: pytest.fail("duplicate physical pulse"),
    )
    assert (
        first
        == duplicate
        == light.envelope(
            REQUEST, body_journal_id=body.identity(), **light.receipt(False)
        )
    )
    assert actions == [("setup", 22), "off", "on", "off", "close"]
    assert body.inspect(REQUEST)["context"] == {
        "action": "pulse",
        "mode": "hardware",
        "pin": 22,
    }


def test_atomic_claim_and_idempotent_transition(nodes):
    core, _ = nodes
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(lambda _: core.claim(REQUEST, "binding", "deciding"), range(2))
        )
    assert sorted(created for created, _ in outcomes) == [False, True]
    result = light.envelope(REQUEST, action="none", status="skipped")
    first = core.transition(
        REQUEST, "deciding", "skipped", action="none", result=result
    )
    assert (
        core.transition(REQUEST, "deciding", "skipped", action="none", result=result)
        == first
    )
    with pytest.raises(RuntimeError):
        core.transition(REQUEST, "deciding", "ready", action="pulse")
    assert [event["stage"] for event in core.inspect(REQUEST)["history"]] == [
        "deciding",
        "skipped",
    ]
