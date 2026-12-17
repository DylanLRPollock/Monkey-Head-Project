"""Read-only local workload snapshot for the Huey dropdown."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

MAX_BODY = 2**20


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get_local(port, path):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(f"http://127.0.0.1:{port}/{path}", timeout=1) as reply:
        data = reply.read(MAX_BODY + 1)
    if len(data) > MAX_BODY:
        raise ValueError("oversize response")
    return json.loads(data)


def ollama(path):
    models = get_local(11434, "api/" + path)["models"]
    if not isinstance(models, list):
        raise ValueError("invalid model list")
    return models


def rows(models):
    out = {}
    for item in models:
        if not isinstance(item, dict):
            continue
        tag = item.get("model") or item.get("name")
        if not isinstance(tag, str) or not re.fullmatch(
            r"[\w./:@+-]{1,200}", tag, re.ASCII
        ):
            continue
        size = item.get("size_vram")
        out[tag] = size if type(size) is int and size >= 0 else None
    return out


def read_models(path):
    try:
        return rows(ollama(path))
    except (OSError, KeyError, ValueError, TypeError):
        return None


def comfy_queue():
    try:
        data = get_local(8188, "queue")
        running, pending = data["queue_running"], data["queue_pending"]
        if not isinstance(running, list) or not isinstance(pending, list):
            return None
        return {"running": len(running), "queued": len(pending)}
    except (OSError, KeyError, ValueError, TypeError):
        return None


def snapshot():
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {
            "installed": pool.submit(read_models, "tags"),
            "loaded": pool.submit(read_models, "ps"),
            "comfy": pool.submit(comfy_queue),
        }
        return {key: task.result() for key, task in tasks.items()}


if __name__ == "__main__":
    print(json.dumps(snapshot(), separators=(",", ":")))
