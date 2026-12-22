import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKER = Path.home() / ".local/share/huey/whisper-worker/worker.py"
MODEL = "qwen3.6:35b"
UNITS = {"qwen": "ollama.service", "whisper": "huey-whisper.service"}


def result(state, label, action=None):
    return {"state": state, "label": label, "action": action}


def run(args, timeout=4):
    return subprocess.run(
        args, check=True, text=True, capture_output=True, timeout=timeout
    ).stdout


def service(kind, *args, timeout=4):
    return run(["/usr/bin/systemctl", "--user", *args, UNITS[kind]], timeout)


def qwen_status():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:11434/api/ps", timeout=2) as response:
            models = json.load(response)["models"]

        def find_model(name):
            return next(
                (m for m in models if name in (m.get("name"), m.get("model"))), None
            )

        model = find_model(MODEL)
        if model is None:
            data = result("off", "Not loaded")
        else:
            vram = model.get("size_vram")
            label = (
                f"Loaded · {vram / 2**30:.1f} GiB VRAM"
                if isinstance(vram, (int, float))
                else "Loaded"
            )
            data = result("on", label)
        embedding = find_model("embeddinggemma:latest")
        if embedding is not None:
            vram = embedding.get("size_vram")
            data["embedding_vram"] = vram if type(vram) is int and vram >= 0 else None
        return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    try:
        props = dict(
            line.split("=", 1)
            for line in service(
                "qwen", "show", "-p", "LoadState", "-p", "ActiveState"
            ).splitlines()
            if "=" in line
        )
        if (
            props.get("LoadState") == "loaded"
            and props.get("ActiveState") == "inactive"
        ):
            return result("unknown", "Ollama stopped", "start")
        if props.get("ActiveState") == "activating":
            return result("unknown", "Ollama starting…", "status")
        if props.get("ActiveState") == "failed":
            return result("unknown", "Ollama service failed", "status")
    except (OSError, subprocess.SubprocessError):
        pass
    return result("unknown", "Ollama not responding", "status")


def whisper_status():
    props = dict(
        line.split("=", 1)
        for line in service(
            "whisper", "show", "-p", "LoadState", "-p", "ActiveState"
        ).splitlines()
        if "=" in line
    )
    if props.get("LoadState") != "loaded" or not WORKER.is_file():
        return result("unknown", "Whisper worker not configured", "status")
    current = props.get("ActiveState")
    if current == "active":
        ready = json.loads(run([sys.executable, str(WORKER), "status"], 3))
        if ready.get("ok") is True and ready.get("model") == "large-v3":
            return result(
                "on",
                (
                    "Ready · CUDA FP16"
                    if (ready.get("device"), ready.get("precision"))
                    == ("cuda", "float16")
                    else "Ready"
                ),
            )
        return result("unknown", "Worker not ready", "status")
    if current == "inactive":
        return result("off", "Not loaded")
    message = {
        "activating": "Starting…",
        "deactivating": "Stopping…",
        "failed": "Service failed",
    }.get(current, "Status unavailable")
    return result("unknown", message, "status")


def status(kind):
    try:
        return qwen_status() if kind == "qwen" else whisper_status()
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return result("unknown", "Status unavailable", "status")


# Shared advisory cutoff for the i9's two GPU sensors.
LOAD_CUTOFF_C = 80


def temperature_pair(output):
    if not re.search(r"^\s*Attached GPUs\s*:\s*1\s*$", output, re.M):
        raise ValueError("Expected exactly one NVIDIA GPU")
    names = ("GPU Current Temp", "Memory Current Temp")
    readings = []
    for name in names:
        m = re.search(r"^\s*" + name + r"\s*:\s*(\d+)\s*C\s*$", output, re.M)
        if not m or not 0 <= int(m[1]) <= 120:
            raise ValueError("Temperature unavailable")
        readings.append(int(m[1]))
    return tuple(readings)


def load_block_reason():
    try:
        output = run(["/usr/bin/nvidia-smi", "-q", "-d", "TEMPERATURE"], 5)
        core, hbm = temperature_pair(output)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "Load paused · can't verify both temperatures"
    if max(core, hbm) >= LOAD_CUTOFF_C:
        return f"Load paused · Core {core}°C / HBM {hbm}°C"
    return ""


def handle(kind, action):
    if action == "status":
        return status(kind)
    before = status(kind)
    if action == "start":
        if kind != "qwen" or before["action"] != "start":
            return before
        try:
            service(kind, "start", "--no-block", timeout=5)
            for _ in range(10):
                after = status(kind)
                if after["state"] != "unknown":
                    return after
                time.sleep(0.5)
        except (OSError, subprocess.SubprocessError):
            after = status(kind)
            after["notice"] = "Could not start Ollama"
            return after
        after = status(kind)
        after["notice"] = (
            "Ollama did not become ready" if after["state"] == "unknown" else ""
        )
        return after

    expected, desired = ("off", "on") if action == "load" else ("on", "off")
    if before["state"] != expected:
        return before
    if action == "load":
        blocked = load_block_reason()
        if blocked:
            before["notice"] = blocked
            return before
    notice = ""
    try:
        helper = HERE / ("models.py" if kind == "qwen" else "whisper-menu.py")
        output = run([sys.executable, str(helper), action], timeout=210).strip()
        if kind == "whisper" and "needs at least 5 GiB free" in output:
            notice = "Needs at least 5 GiB free"
        if kind == "qwen" and "model not installed" in output:
            notice = "Qwen model not installed"
    except subprocess.TimeoutExpired:
        notice = "Request timed out"
    except (OSError, subprocess.SubprocessError):
        notice = "Could not change model state"
    after = status(kind)
    if after["state"] != desired or notice:
        after["notice"] = notice or (
            "Load not confirmed" if action == "load" else "Unload not confirmed"
        )
    return after


if __name__ == "__main__":
    kind, action = sys.argv[1:]
    if kind not in UNITS or action not in {"status", "start", "load", "unload"}:
        sys.exit(2)
    print(json.dumps(handle(kind, action)))
