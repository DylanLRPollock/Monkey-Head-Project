"""Read-only First Light deployment diagnostics (no actuation or generation)."""

from __future__ import annotations

import importlib.util
import os
from typing import Any

from .first_light_journal import FirstLightJournal


def journal_health(journal: FirstLightJournal) -> dict[str, object]:
    """Check the existing database and coarse filesystem access without writes."""
    try:
        identity = journal.identity(check_integrity=True)
    except FileNotFoundError:
        return {"status": "not_initialized", "journal_id": None}
    except Exception:
        return {"status": "unreadable_or_invalid", "journal_id": None}
    writable = os.access(journal.path, os.W_OK) and os.access(
        journal.path.parent, os.W_OK
    )
    return {"status": "ok" if writable else "not_writable", "journal_id": identity}


def model_health(model: str | None, *, mock: bool) -> dict[str, object]:
    """Check a local Ollama inventory, without generation or downloading models."""
    if mock:
        return {"status": "mock", "model": "mock"}
    try:
        from ollama import Client
    except ImportError:
        return {"status": "client_missing", "model": model}
    try:
        client = Client(host="http://127.0.0.1:11434", timeout=5, trust_env=False)
        models = client.list().models or []
        names = {entry.model for entry in models}
    except Exception:
        return {"status": "unavailable", "model": model}
    normalized = model or ""
    if ":" not in normalized.rsplit("/", 1)[-1]:
        normalized += ":latest"
    return {
        "status": "installed" if normalized in names else "not_installed",
        "model": model,
    }


def gpio_health(pin: int | None) -> dict[str, object]:
    """Report only dependency presence, never open GPIO or assert wiring works."""
    if pin is None:
        return {"status": "simulated", "pin": None}
    if not 4 <= pin <= 27:
        return {"status": "invalid_pin", "pin": pin}
    try:
        present = importlib.util.find_spec("gpiozero") is not None
    except (ImportError, ValueError):
        present = False
    return {"status": "package_present" if present else "package_missing", "pin": pin}


def body_health(journal: FirstLightJournal, pin: int | None) -> dict[str, object]:
    return {
        "journal": journal_health(journal),
        "mode": "simulate" if pin is None else "hardware",
        "gpio": gpio_health(pin),
    }


def require_object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Malformed readiness report")
    return value


def readiness_issues(
    core: dict[str, object],
    body: dict[str, object],
    *,
    expected_body_id: str,
    expected_mode: str,
) -> list[str]:
    """Validate fixed readiness fields and explain blockers without remote text."""
    issues = []
    if require_object(core.get("journal")).get("status") != "ok":
        issues.append("core_journal")
    if require_object(core.get("model")).get("status") not in ("mock", "installed"):
        issues.append("core_model")
    if body.get("transport") == "unavailable":
        return [*issues, "body_transport"]
    journal = require_object(body.get("journal"))
    if journal.get("status") != "ok":
        issues.append("body_journal")
    if journal.get("journal_id") != expected_body_id:
        issues.append("body_identity")
    if body.get("mode") != expected_mode:
        issues.append("body_mode")
    gpio = require_object(body.get("gpio"))
    permitted = "simulated" if expected_mode == "simulate" else "package_present"
    if gpio.get("status") != permitted:
        issues.append("body_gpio")
    return issues
