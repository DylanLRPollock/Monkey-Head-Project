import json
import subprocess
import sys
import time
from pathlib import Path

unit = "huey-whisper.service"
worker = Path.home() / ".local/share/huey/whisper-worker/worker.py"


def systemctl(*args, timeout=4):
    return subprocess.check_output(
        ["/usr/bin/systemctl", "--user", *args],
        text=True,
        stderr=subprocess.PIPE,
        timeout=timeout,
    ).strip()


def state():
    return systemctl("show", "-p", "ActiveState", "--value", unit)


def free_vram():
    out = subprocess.check_output(
        [
            "/usr/bin/nvidia-smi",
            "--query-gpu=name,memory.free",
            "--format=csv,noheader,nounits",
        ],
        text=True,
        timeout=5,
    )
    return int(next(row.split(",")[-1] for row in out.splitlines() if "V100" in row))


action = sys.argv[1]
notice = None
try:
    current = state()
    if action == "load" and current != "active":
        if free_vram() < 5120:
            raise RuntimeError("needs at least 5 GiB free")
        systemctl("start", unit, timeout=125)
    elif action == "unload" and current == "active":
        subprocess.check_output(
            [sys.executable, str(worker), "unload"], stderr=subprocess.PIPE, timeout=185
        )
        for _ in range(20):
            if state() == "inactive":
                break
            time.sleep(0.1)
except RuntimeError as e:
    notice = str(e)
except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
    notice = "could not change state" if action != "status" else "status unavailable"

try:
    current = state()
    loaded = current == "active"
    label = {
        "active": "ready · CUDA FP16",
        "activating": "loading…",
        "deactivating": "unloading…",
        "failed": "service failed",
        "inactive": "not loaded",
    }.get(current, "status unavailable")
except (OSError, subprocess.SubprocessError):
    loaded, label = None, "status unavailable"
print(
    json.dumps({"loaded": loaded, "label": "Whisper large-v3 · " + (notice or label)})
)
