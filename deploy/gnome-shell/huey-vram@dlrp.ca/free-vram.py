"""Request graceful unloading for the three Huey models, then measure VRAM."""

import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

TARGETS = {"qwen3.6:35b": "Qwen", "embeddinggemma:latest": "EmbeddingGemma"}
UNIT = "huey-whisper.service"
BASE = "http://127.0.0.1:11434"
HTTP = build_opener(ProxyHandler({}))
ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    subprocess.SubprocessError,
)


def run(*args, timeout=5):
    return subprocess.run(
        args, text=True, capture_output=True, check=True, timeout=timeout
    ).stdout


def api(path, payload=None):
    request = Request(
        BASE + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with HTTP.open(request, timeout=5) as reply:
        return json.load(reply)


def resident():
    models = api("/api/ps")["models"]
    if not isinstance(models, list):
        raise ValueError("Invalid model list")
    names = set()
    for model in models:
        name = model.get("name") or model.get("model")
        if not isinstance(name, str) or not name:
            raise ValueError("Invalid model name")
        names.add(name)
    return names


def unit_state(unit):
    result = run(
        "/usr/bin/systemctl",
        "--user",
        "show",
        "-p",
        "LoadState",
        "-p",
        "ActiveState",
        unit,
    )
    props = dict(line.split("=", 1) for line in result.splitlines() if "=" in line)
    if props.get("LoadState") == "not-found":
        return "inactive"
    return props["ActiveState"]


def remaining_vram():
    output = run(
        "/usr/bin/nvidia-smi",
        "--query-gpu=name,memory.used,memory.total",
        "--format=csv,noheader,nounits",
    )
    rows = output.splitlines()
    if len(rows) != 1:
        raise ValueError("Expected one V100")
    name, used, total = rows[0].split(",")
    if "V100" not in name or not 0 <= int(used) <= int(total) or int(total) <= 0:
        raise ValueError("Invalid VRAM reading")
    return int(used)


def unload_whisper():
    state = unit_state(UNIT)
    if state in {"inactive", "failed"}:
        return
    if state == "active":
        worker = Path.home() / ".local/share/huey/whisper-worker/worker.py"
        reply = json.loads(run(sys.executable, str(worker), "unload", timeout=185))
        if reply.get("ok") is not True:
            raise ValueError("Worker did not accept unload")
    elif state != "deactivating":
        raise ValueError("Worker is busy starting")
    for _ in range(12):
        if unit_state(UNIT) in {"inactive", "failed"}:
            return
        time.sleep(0.25)
    raise ValueError("Whisper still active")


def ollama_unload():
    try:
        names = resident()
    except ERRORS:
        # A stopped local unit is not a reason to start it to unload models.
        if unit_state("ollama.service") in {"inactive", "failed"}:
            return [], 0
        raise
    targets = names & TARGETS.keys()
    for name in sorted(targets):
        try:
            api(
                "/api/generate",
                {"model": name, "prompt": "", "keep_alive": 0, "stream": False},
            )
        except ERRORS:
            # Report actual final residency rather than assuming a request succeeded.
            continue
    if targets:
        for _ in range(6):
            names = resident()
            if not (names & TARGETS.keys()):
                break
            time.sleep(0.35)
    return [TARGETS[name] for name in sorted(names & TARGETS.keys())], len(
        names - TARGETS.keys()
    )


def measure():
    try:
        return remaining_vram()
    except ERRORS:
        return None


def clear():
    before = measure()
    not_cleared = []
    other = None
    try:
        not_done, other = ollama_unload()
        not_cleared.extend(not_done)
    except ERRORS:
        not_cleared.append("Ollama unverified")
    try:
        unload_whisper()
    except ERRORS:
        not_cleared.append("Whisper unverified")
    try:
        run(
            sys.executable,
            str(Path(__file__).with_name("kokoro-voice.py")),
            "purge",
            timeout=45,
        )
    except ERRORS:
        not_cleared.append("Kokoro unverified")
    after = measure()
    if before is None or after is None:
        memory = (
            "VRAM reading unavailable"
            if after is None
            else f"{after:,} MiB still in use"
        )
    elif before >= after:
        memory = f"{before - after:,} MiB freed · {after:,} MiB in use"
    else:
        memory = f"{after:,} MiB in use · usage rose"
    notes = []
    if not_cleared:
        notes.append("Not cleared: " + ", ".join(not_cleared))
    if other:
        notes.append(f"Other Ollama models left alone: {other}")
    if after and not notes:
        notes.append("Driver or other app memory may remain.")
    return {"memory": memory, "note": "\n".join(notes)}


if __name__ == "__main__":
    if sys.argv[1:] != ["--confirmed"]:
        raise SystemExit("Confirm from the Huey dropdown first.")
    print(json.dumps(clear()))
