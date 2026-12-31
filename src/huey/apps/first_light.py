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
import time
from collections.abc import Callable
from typing import BinaryIO

MAX_MESSAGE_BYTES = 4096
PULSE_SECONDS = 0.5
SSH_COMMAND = "huey-first-light-v1"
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
    """Model outputs are data, never code; dispatch only the allowlisted cue."""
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


def demo(text: str) -> dict[str, object]:
    """Exercise the same Core and Body logic locally, without a network or LED."""
    message = decode_message(encode_message({"text": text}))
    return core_request(
        message,
        mock_walnut,
        lambda action: body_request(decode_message(encode_message(action)), pin=None),
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="role", required=True)
    local = roles.add_parser("demo", help="offline simulation")
    local.add_argument("text")
    console = roles.add_parser("console", help="send text to the Core SSH alias")
    console.add_argument("--core-host", required=True)
    console.add_argument("text")
    core = roles.add_parser("core", help="read operator JSON from stdin")
    core.add_argument("--pi-host", required=True)
    model = core.add_mutually_exclusive_group(required=True)
    model.add_argument("--model")
    model.add_argument("--mock-model", action="store_true")
    body = roles.add_parser("body", help="read the single fixed cue from stdin")
    output = body.add_mutually_exclusive_group(required=True)
    output.add_argument("--simulate", action="store_true")
    output.add_argument("--pin", type=int, help="explicit BCM pin of bench LED")
    return parser.parse_args(argv)


def dispatch(args: argparse.Namespace) -> dict[str, object]:
    if args.role == "demo":
        return demo(args.text)
    if args.role == "console":
        message = {"text": args.text}
        operator_text(message)
        result = ssh_exchange(args.core_host, message, timeout=90)
        if result == {"action": "none", "status": "skipped"}:
            return result
        return validate_receipt(result)
    if args.role == "core":

        def decide(text: str) -> str:
            if args.mock_model:
                return mock_walnut(text)
            return ollama_walnut(text, args.model)

        return core_request(
            read_message(sys.stdin.buffer),
            decide,
            lambda action: ssh_exchange(args.pi_host, action, timeout=15),
        )
    return body_request(read_message(sys.stdin.buffer), pin=args.pin)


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
    except Exception as exc:
        # Do not echo untrusted model stdout, operator messages or SSH stderr.
        print(f"First Light failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
