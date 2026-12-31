"""First Light: a deliberately small, opt-in Huey Core / Body proof loop.

The console sends text, Core interprets it, and Body accepts only a single
bounded light pulse. SSH supplies transport and authentication; no listening
service, arbitrary tool execution, or remotely chosen GPIO pin is needed.
"""

from __future__ import annotations

import argparse
import json
import re
import signal

# Fixed SSH executable and argument list; no user-supplied shell commands.
import subprocess  # nosec B404
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from .first_light_journal import FirstLightJournal, default_journal, fingerprint
from .first_light_readiness import (
    body_health,
    journal_health,
    model_health,
    readiness_issues,
)

MAX_MESSAGE_BYTES = 4096
PULSE_SECONDS = 0.5
SSH_COMMAND = "huey-first-light-v3"
PROTOCOL_VERSION = 3
ACTION_SCHEMA = {
    "type": "object",
    "properties": {"action": {"type": "string", "enum": ["pulse", "none"]}},
    "required": ["action"],
    "additionalProperties": False,
}
SYSTEM_PROMPT = (
    "You are Huey's replaceable Walnut model. Given the operator's message, "
    "choose pulse only for an unambiguous request to flash the First Light LED "
    "once; otherwise choose none. Return only the action JSON object. "
    "Never return GPIO pins, durations, shell commands, or other fields."
)


def decode_message(raw: bytes) -> dict[str, object]:
    """Reject oversize, non-object, and ambiguous duplicate-key messages."""
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("First Light message is too large")

    def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    data = json.loads(raw, object_pairs_hook=unique_pairs)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def encode_message(message: dict[str, object]) -> bytes:
    raw = json.dumps(message, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("First Light message is too large")
    return raw


def read_message(stream: BinaryIO) -> dict[str, object]:
    return decode_message(stream.read(MAX_MESSAGE_BYTES + 1))


def operator_text(message: dict[str, object]) -> str:
    text = message.get("text")
    if set(message) != {"text"} or not isinstance(text, str) or not text.strip():
        raise ValueError("Expected a nonempty operator text message")
    return text


def model_action(raw: str) -> str:
    message = decode_message(raw.encode("utf-8"))
    action = message.get("action")
    if set(message) != {"action"} or action not in ("pulse", "none"):
        raise ValueError("Model returned an unsupported First Light action")
    return str(action)


def mock_walnut(text: str) -> str:
    """Deterministic input for an offline check, not a language model."""
    action = "pulse" if text.strip().casefold() == "flash first light" else "none"
    return json.dumps({"action": action})


def ollama_walnut(text: str, model: str) -> str:
    """Use the existing optional Ollama client against Core's local server."""
    try:
        from ollama import Client
    except ImportError as exc:
        raise RuntimeError("Install the optional Ollama client on Core") from exc

    client = Client(host="http://127.0.0.1:11434", timeout=45, trust_env=False)
    response = client.generate(
        model=model,
        prompt=text,
        system=SYSTEM_PROMPT,
        stream=False,
        format=ACTION_SCHEMA,
        options={"temperature": 0, "num_predict": 256},
        think=False,
    )
    if response.done is not True or response.done_reason == "length":
        raise ValueError("Ollama response did not complete")
    if not isinstance(response.response, str):
        raise ValueError("Ollama did not return an action")
    return response.response


def ssh_exchange(
    host: str, message: dict[str, object], *, timeout: int
) -> dict[str, object]:
    """Send JSON on stdin to a preconfigured, restricted SSH key/host alias."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", host):
        raise ValueError("Use a configured SSH host alias")
    # This executes a constant remote command with an allowlisted SSH alias.
    result = subprocess.run(  # nosec B603 B607
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ClearAllForwardings=yes",
            "-o",
            "ControlMaster=no",
            "-o",
            "ControlPath=none",
            "-o",
            "ConnectTimeout=5",
            "--",
            host,
            SSH_COMMAND,
        ],
        input=encode_message(message),
        capture_output=True,
        timeout=timeout,
        check=True,
    )
    return decode_message(result.stdout)


def receipt(simulated: bool) -> dict[str, object]:
    return {"action": "pulse", "status": "complete", "simulated": simulated}


def validate_receipt(message: dict[str, object]) -> dict[str, object]:
    if (
        message.keys() != {"action", "status", "simulated"}
        or message["action"] != "pulse"
        or message["status"] != "complete"
        or type(message["simulated"]) is not bool
    ):
        raise ValueError("Invalid First Light completion receipt")
    return message


def core_request(
    message: dict[str, object],
    decide: Callable[[str], str],
    send_to_body: Callable[[dict[str, object]], dict[str, object]],
) -> dict[str, object]:
    """Pure v1 helper; the live CLI uses journaled_core for durable dispatch."""
    action = model_action(decide(operator_text(message)))
    if action == "none":
        return {"action": "none", "status": "skipped"}
    return validate_receipt(send_to_body({"action": "pulse"}))


def body_request(
    message: dict[str, object],
    *,
    pin: int | None,
    pause: Callable[[float], None] = time.sleep,
) -> dict[str, object]:
    """Pulse once and release the configured output; None is simulation only."""
    if message != {"action": "pulse"}:
        raise ValueError("Body accepts only the fixed pulse action")
    if pin is None:
        # Use the same logical GPIO controller that Huey already exposes.
        from huey.hardware.gpio import GPIOController

        controller = GPIOController()
        controller.write(22, True)
        try:
            pause(PULSE_SECONDS)
        finally:
            controller.write(22, False)
        return receipt(simulated=True)

    if not 4 <= pin <= 27:
        raise ValueError("Choose an explicitly wired BCM GPIO pin from 4 to 27")
    from huey.hardware.drivers import GPIOZeroDigitalActuator

    light = GPIOZeroDigitalActuator("first_light", {"pin": pin})
    light.setup()
    try:
        light.perform("off")
        light.perform("on")
        pause(PULSE_SECONDS)
    finally:
        light.shutdown()
    return receipt(simulated=False)


class RequestStateError(RuntimeError):
    """A safe, operator-readable state error, not raw model or transport text."""


def validate_request_id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("First Light request ID must be 32 lowercase hex digits")
    return value


def envelope(request_id: str, **fields: object) -> dict[str, object]:
    return {
        "version": PROTOCOL_VERSION,
        "request_id": validate_request_id(request_id),
        **fields,
    }


def payload(
    message: dict[str, object], fields: set[str]
) -> tuple[str, dict[str, object]]:
    if (
        set(message) != fields | {"version", "request_id"}
        or type(message.get("version")) is not int
        or message["version"] != PROTOCOL_VERSION
    ):
        raise ValueError("Invalid First Light v3 envelope")
    return validate_request_id(message["request_id"]), {
        field: message[field] for field in fields
    }


def validate_result(
    message: dict[str, object],
    request_id: str,
    *,
    simulated: bool | None = None,
    body_journal_id: str | None = None,
) -> dict[str, object]:
    """Check the envelope against the request ID, mode and Body identity."""
    if message.get("action") == "none":
        actual, data = payload(message, {"action", "status"})
        if simulated is not None or data != {"action": "none", "status": "skipped"}:
            raise ValueError("Invalid First Light skip receipt")
    else:
        actual, data = payload(
            message, {"action", "status", "simulated", "body_journal_id"}
        )
        returned_id = validate_request_id(data.pop("body_journal_id"))
        if body_journal_id is not None and returned_id != body_journal_id:
            raise ValueError("Body journal identity does not match the receipt")
        validate_receipt(data)
        if simulated is not None and data["simulated"] is not simulated:
            raise ValueError("Body mode does not match the requested mode")
    if actual != request_id:
        raise ValueError("First Light receipt has a different request ID")
    return message


def journaled_core(
    message: dict[str, object],
    decide: Callable[[str], str],
    send_to_body: Callable[[dict[str, object]], dict[str, object]],
    *,
    journal: FirstLightJournal,
    destination: str,
    model: str,
    simulated: bool,
    body_journal_id: str,
) -> dict[str, object]:
    """Persist a decision before dispatch, and reuse it on a same-ID retry."""
    request_id, data = payload(message, {"text"})
    text = operator_text(data)
    validate_request_id(body_journal_id)
    core_id = journal.identity()
    context: dict[str, object] = {
        "destination": destination,
        "model": model,
        "simulated": simulated,
        "body_journal_id": body_journal_id,
    }
    binding = fingerprint({"text": text, **context})
    created, record = journal.claim(
        request_id, binding, "deciding", context=context, expected_id=core_id
    )
    if created:
        try:
            action = model_action(decide(text))
        except (Exception, KeyboardInterrupt):
            journal.transition(
                request_id, "deciding", "decision_failed", expected_id=core_id
            )
            raise
        if action == "none":
            result = envelope(request_id, action="none", status="skipped")
            journal.transition(
                request_id,
                "deciding",
                "skipped",
                action=action,
                result=result,
                expected_id=core_id,
            )
            return result
        record = journal.transition(
            request_id, "deciding", "ready", action=action, expected_id=core_id
        )

    if record.stage in ("complete", "skipped") and record.result is not None:
        expected = simulated if record.stage == "complete" else None
        expected_action = "pulse" if record.stage == "complete" else "none"
        if record.result.get("action") != expected_action:
            raise ValueError("Stored receipt does not match the Core state")
        return validate_result(
            record.result,
            request_id,
            simulated=expected,
            body_journal_id=body_journal_id,
        )
    if record.stage != "ready" or record.action != "pulse":
        raise RequestStateError(
            "No dispatch: the request has an unfinished or failed decision; inspect Core."
        )
    # A lost receipt leaves Core ready. Reusing the same ID is safe only with
    # the same Body and its intact journal; Body claims before touching GPIO.
    result = validate_result(
        send_to_body(
            envelope(
                request_id,
                action="pulse",
                mode="simulate" if simulated else "hardware",
                body_journal_id=body_journal_id,
            )
        ),
        request_id,
        simulated=simulated,
        body_journal_id=body_journal_id,
    )
    journal.transition(
        request_id,
        "ready",
        "complete",
        action="pulse",
        result=result,
        expected_id=core_id,
    )
    return result


def journaled_body(
    message: dict[str, object],
    *,
    journal: FirstLightJournal,
    pin: int | None,
    pause: Callable[[float], None] = time.sleep,
) -> dict[str, object]:
    """Claim once, before any output; return stored completions on replays."""
    request_id, data = payload(message, {"action", "mode", "body_journal_id"})
    expected_id = validate_request_id(data.pop("body_journal_id"))
    mode = "simulate" if pin is None else "hardware"
    if data != {"action": "pulse", "mode": mode}:
        raise ValueError("Body accepts only a pulse matching its configured mode")
    if pin is not None and not 4 <= pin <= 27:
        raise ValueError("Choose an explicitly wired BCM GPIO pin from 4 to 27")
    if journal.identity() != expected_id:
        raise RequestStateError("Body journal identity mismatch; no action taken")
    with journal.exclusive_body():
        context: dict[str, object] = {"action": "pulse", "mode": mode, "pin": pin}
        binding = fingerprint(context)
        created, record = journal.claim(
            request_id, binding, "claimed", context=context, expected_id=expected_id
        )
        if not created:
            if record.stage == "complete" and record.result is not None:
                return validate_result(
                    record.result,
                    request_id,
                    simulated=pin is None,
                    body_journal_id=expected_id,
                )
            raise RequestStateError(
                "No replay: Body may have acted already. Inspect its journal and LED."
            )
        try:
            result = envelope(
                request_id,
                body_journal_id=expected_id,
                **body_request({"action": "pulse"}, pin=pin, pause=pause),
            )
        except (Exception, KeyboardInterrupt):
            journal.transition(
                request_id,
                "claimed",
                "uncertain",
                action="pulse",
                expected_id=expected_id,
            )
            raise
        journal.transition(
            request_id,
            "claimed",
            "complete",
            action="pulse",
            result=result,
            expected_id=expected_id,
        )
        return result


def demo(text: str) -> dict[str, object]:
    """Run the journaled protocol offline in a temporary private directory."""
    request_id = uuid.uuid4().hex
    message = decode_message(encode_message(envelope(request_id, text=text)))
    with tempfile.TemporaryDirectory(prefix="huey-first-light-") as directory:
        root = Path(directory)
        core = FirstLightJournal(root / "core.sqlite3", "core")
        body = FirstLightJournal(root / "body.sqlite3", "body")
        core.initialize()
        body_id = body.initialize()
        return journaled_core(
            message,
            mock_walnut,
            lambda action: journaled_body(
                decode_message(encode_message(action)),
                journal=body,
                pin=None,
            ),
            journal=core,
            destination="local-demo",
            model="mock",
            simulated=True,
            body_journal_id=body_id,
        )


def probe_id(message: dict[str, object]) -> str:
    request_id, data = payload(message, {"operation"})
    if data != {"operation": "probe"}:
        raise ValueError("Invalid readiness probe")
    return request_id


def core_probe(args: argparse.Namespace, request_id: str) -> dict[str, object]:
    core: dict[str, object] = {
        "journal": journal_health(FirstLightJournal(args.journal, "core")),
        "model": model_health(args.model, mock=args.mock_model),
    }
    try:
        result = ssh_exchange(
            args.pi_host, envelope(request_id, operation="probe"), timeout=15
        )
        actual, body = payload(result, {"journal", "mode", "gpio"})
        if actual != request_id:
            raise ValueError("Mismatched Body probe")
        issues = readiness_issues(
            core,
            body,
            expected_body_id=args.body_journal_id,
            expected_mode="hardware" if args.live_body else "simulate",
        )
    except Exception:
        body = {"transport": "unavailable"}
        issues = readiness_issues(
            core,
            body,
            expected_body_id=args.body_journal_id,
            expected_mode="hardware" if args.live_body else "simulate",
        )
    return envelope(
        request_id,
        operation="probe",
        status="blocked" if issues else "preflight_passed",
        issues=issues,
        core=core,
        body=body,
        actuation_verified=False,
    )


def console_probe(host: str) -> dict[str, object]:
    request_id = uuid.uuid4().hex
    try:
        result = ssh_exchange(host, envelope(request_id, operation="probe"), timeout=30)
    except (OSError, subprocess.SubprocessError, ValueError):
        return envelope(
            request_id,
            operation="probe",
            status="blocked",
            issues=["core_transport_or_protocol"],
            core={},
            body={},
            actuation_verified=False,
        )
    actual, data = payload(
        result, {"operation", "status", "issues", "core", "body", "actuation_verified"}
    )
    if (
        actual != request_id
        or data["operation"] != "probe"
        or data["actuation_verified"] is not False
        or data["status"] not in ("blocked", "preflight_passed")
        or not isinstance(data["issues"], list)
        or bool(data["issues"]) != (data["status"] == "blocked")
    ):
        raise ValueError("Malformed Core readiness response")
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="role", required=True)
    local = roles.add_parser("demo", help="offline simulation")
    local.add_argument("text")
    console = roles.add_parser("console", help="send text to the Core SSH alias")
    console.add_argument("--core-host", required=True)
    console.add_argument(
        "--request-id",
        type=validate_request_id,
        help="reuse the same ID and text after a lost receipt",
    )
    console.add_argument("text")
    doctor = roles.add_parser(
        "doctor", help="read-only console-to-Core-to-Body preflight"
    )
    doctor.add_argument("--core-host", required=True)
    init = roles.add_parser("init", help="locally initialize or migrate a journal")
    init.add_argument("node", choices=["core", "body"])
    init.add_argument("--journal", type=Path)
    core = roles.add_parser("core", help="read operator JSON from stdin")
    core.add_argument("--pi-host", required=True)
    core.add_argument("--body-journal-id", type=validate_request_id, required=True)
    core.add_argument("--journal", type=Path, default=default_journal("core"))
    core.add_argument(
        "--live-body",
        action="store_true",
        help="explicitly expect a hardware rather than simulated pulse",
    )
    model = core.add_mutually_exclusive_group(required=True)
    model.add_argument("--model")
    model.add_argument("--mock-model", action="store_true")
    body = roles.add_parser("body", help="read the single fixed cue from stdin")
    body.add_argument("--journal", type=Path, default=default_journal("body"))
    output = body.add_mutually_exclusive_group(required=True)
    output.add_argument("--simulate", action="store_true")
    output.add_argument("--pin", type=int, help="explicit BCM pin of bench LED")
    status = roles.add_parser("status", help="inspect one local durable request")
    status.add_argument("node", choices=["core", "body"])
    status.add_argument("request_id", type=validate_request_id)
    status.add_argument("--journal", type=Path)
    return parser.parse_args(argv)


def dispatch(args: argparse.Namespace) -> dict[str, object]:
    if args.role == "demo":
        return demo(args.text)
    if args.role == "init":
        journal = FirstLightJournal(
            args.journal or default_journal(args.node), args.node
        )
        return {"role": args.node, "journal_id": journal.initialize()}
    if args.role == "doctor":
        return console_probe(args.core_host)
    if args.role == "status":
        journal = FirstLightJournal(
            args.journal or default_journal(args.node), args.node
        )
        return journal.inspect(args.request_id)
    if args.role == "console":
        request_id = args.request_id or uuid.uuid4().hex
        operator_text({"text": args.text})
        message = envelope(request_id, text=args.text)
        # Display before contacting Core; the operator can recover this ID
        # even when transport fails. stdout remains machine-readable JSON.
        print(f"First Light request ID: {request_id}", file=sys.stderr, flush=True)
        return validate_result(
            ssh_exchange(args.core_host, message, timeout=90), request_id
        )
    return receive(args)


def receive(args: argparse.Namespace) -> dict[str, object]:
    message = read_message(sys.stdin.buffer)
    if message.get("operation") == "probe":
        request_id = probe_id(message)
        if args.role == "core":
            return core_probe(args, request_id)
        return envelope(
            request_id, **body_health(FirstLightJournal(args.journal, "body"), args.pin)
        )
    if args.role == "core":

        def decide(text: str) -> str:
            if args.mock_model:
                return mock_walnut(text)
            return ollama_walnut(text, args.model)

        return journaled_core(
            message,
            decide,
            lambda action: ssh_exchange(args.pi_host, action, timeout=15),
            journal=FirstLightJournal(args.journal, "core"),
            destination=args.pi_host,
            model="mock" if args.mock_model else f"ollama:{args.model}",
            simulated=not args.live_body,
            body_journal_id=args.body_journal_id,
        )
    return journaled_body(
        message,
        journal=FirstLightJournal(args.journal, "body"),
        pin=args.pin,
    )


def interrupt(_signum: int, _frame: object) -> None:
    """Allow graceful termination to run Body's cleanup block."""
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.role == "body":
        signal.signal(signal.SIGTERM, interrupt)
        signal.signal(signal.SIGHUP, interrupt)
    try:
        result = dispatch(args)
    except KeyboardInterrupt:
        print("First Light interrupted; no completion receipt", file=sys.stderr)
        return 130
    except RequestStateError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        # Do not echo untrusted model stdout, operator messages or SSH stderr.
        print(f"First Light failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 2 if args.role == "doctor" and result.get("status") == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
