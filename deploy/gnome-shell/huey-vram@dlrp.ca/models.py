import json
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

MODEL = "qwen3.6:35b"
BASE = "http://127.0.0.1:11434"
http = build_opener(ProxyHandler({}))


def api(path, data=None, timeout=2):
    payload = None if data is None else json.dumps(data).encode()
    req = Request(
        BASE + path, data=payload, headers={"Content-Type": "application/json"}
    )
    with http.open(req, timeout=timeout) as reply:
        return json.load(reply)


def resident():
    return next(
        (
            m
            for m in api("/api/ps")["models"]
            if m.get("name") == MODEL or m.get("model") == MODEL
        ),
        None,
    )


def start():
    subprocess.run(
        ["/usr/bin/systemctl", "--user", "start", "--no-block", "ollama.service"],
        check=True,
        timeout=5,
        capture_output=True,
    )
    for _ in range(15):
        try:
            api("/api/version")
            return
        except (URLError, TimeoutError):
            time.sleep(1)
    raise RuntimeError("Ollama did not become ready")


try:
    action = sys.argv[1]
    if action == "load":
        try:
            api("/api/version")
        except (URLError, TimeoutError):
            start()
        names = {m.get("name") for m in api("/api/tags")["models"]}
        if MODEL not in names:
            raise RuntimeError("model not installed")
        if resident() is None:
            api(
                "/api/generate",
                {
                    "model": MODEL,
                    "prompt": "",
                    "stream": False,
                    "keep_alive": -1,
                    "options": {"num_ctx": 8192},
                },
                180,
            )
    elif action == "unload" and resident() is not None:
        api(
            "/api/generate",
            {"model": MODEL, "prompt": "", "stream": False, "keep_alive": 0},
            30,
        )
    m = resident()
    if m is None:
        print("Qwen · not loaded")
    else:
        print(f"Qwen · {m.get('size_vram', 0)/2**30:.1f} GiB VRAM")
except HTTPError as e:
    print(f"Qwen · Ollama returned HTTP {e.code}")
except (URLError, TimeoutError):
    print("Qwen · Ollama unavailable or timed out")
except (RuntimeError, subprocess.SubprocessError, KeyError, ValueError) as e:
    print(f"Qwen · {e}"[:100])
