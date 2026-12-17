import base64
import io
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(
    os.environ.get("HUEY_KOKORO_MODEL_DIR")
    or (Path.home() / ".local/share/huey/kokoro/models")
)
UNIT = "huey-kokoro.service"


def ctl(*args):
    return subprocess.run(
        ["systemctl", "--user", *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=8,
    ).stdout.strip()


def sockpath():
    return str(Path(os.environ["XDG_RUNTIME_DIR"]) / "huey-kokoro" / "voice.sock")


def call(payload, timeout=4):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(timeout)
        sock.connect(sockpath())
        stream = sock.makefile("rwb")
        stream.write(json.dumps(payload).encode() + b"\n")
        stream.flush()
        reply = json.loads(stream.readline(8_000_000))
        if not reply.get("ok"):
            raise ValueError(reply.get("error", "Kokoro request failed"))
        return reply


def state():
    try:
        call({"op": "status"}, 1.5)
        return "on", "Ready · CUDA"
    except (OSError, ValueError):
        if ctl("show", "-p", "ActiveState", "--value", UNIT) in (
            "active",
            "activating",
            "deactivating",
        ):
            return "unknown", "Busy or starting"
        return "off", "Not loaded"


def unload():
    if ctl("show", "-p", "ActiveState", "--value", UNIT) in ("inactive", "failed"):
        return
    call({"op": "unload"}, 35)
    for _ in range(16):
        if ctl("show", "-p", "ActiveState", "--value", UNIT) in ("inactive", "failed"):
            return
        time.sleep(0.25)
    raise RuntimeError("Shutdown not confirmed")


def panel(action):
    notice = ""
    try:
        if action == "load":
            from runpy import run_path

            block = run_path(str(Path(__file__).with_name("panel-backend.py")))[
                "load_block_reason"
            ]()
            if block:
                return {"state": "off", "label": "Not loaded", "notice": block}
            ctl("start", "--no-block", UNIT)
            for _ in range(24):
                current, _ = state()
                if current == "on":
                    break
                if ctl("show", "-p", "ActiveState", "--value", UNIT) == "failed":
                    break
                time.sleep(0.4)
        elif action == "unload":
            unload()
        status, label = state()
        if action == "load" and status != "on":
            notice = "Load not confirmed; check user service log"
        return {
            "state": status,
            "label": label,
            "action": "status" if status == "unknown" else None,
            "notice": notice,
        }
    except Exception:
        try:
            status, label = state()
        except Exception:
            status, label = "unknown", "Status unavailable"
        return {
            "state": status,
            "label": label,
            "action": "status" if status == "unknown" else None,
            "notice": "Kokoro action not confirmed" if action != "status" else "",
        }


def serve():
    import onnxruntime as ort
    import soundfile as sf
    from kokoro_onnx import Kokoro

    session = ort.InferenceSession(
        str(ROOT / "kokoro-v1.0.onnx"), providers=["CUDAExecutionProvider"]
    )
    session.disable_fallback()
    if session.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("CUDA provider did not initialize")
    voice = Kokoro.from_session(session, str(ROOT / "voices-v1.0.bin"))
    voice.create("Huey voice ready.", voice="bm_george", speed=1, lang="en-gb")
    os.umask(0o077)
    path = sockpath()
    try:
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(path)
            server.listen(4)
            while True:
                conn, _ = server.accept()
                stop = False
                with conn:
                    conn.settimeout(3)
                    try:
                        f = conn.makefile("rwb")
                        req = json.loads(f.readline(16384))
                        op = req["op"]
                        if op in ("status", "unload"):
                            stop = op == "unload"
                            reply = {"ok": True}
                        elif op == "speak":
                            text = req["text"]
                            name = req.get("voice", "bm_george")
                            langs = {
                                "af_heart": "en-us",
                                "am_michael": "en-us",
                                "bm_george": "en-gb",
                            }
                            if (
                                not isinstance(text, str)
                                or not 1 <= len(text) <= 800
                                or name not in langs
                            ):
                                raise ValueError("Invalid text or voice")
                            audio, rate = voice.create(
                                text, voice=name, speed=1, lang=langs[name]
                            )
                            buf = io.BytesIO()
                            sf.write(buf, audio, rate, format="WAV")
                            reply = {
                                "ok": True,
                                "wav": base64.b64encode(buf.getvalue()).decode(),
                            }
                        else:
                            raise ValueError("Unknown operation")
                        f.write(json.dumps(reply).encode() + b"\n")
                        f.flush()
                    except (OSError, ValueError, KeyError, TypeError) as error:
                        print(error, file=sys.stderr, flush=True)
                if stop:
                    break
    finally:
        Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "serve":
        serve()
    elif cmd == "speak":
        print(
            call(
                {
                    "op": "speak",
                    "text": sys.argv[2],
                    "voice": sys.argv[3] if len(sys.argv) > 3 else "bm_george",
                },
                35,
            )["wav"]
        )
    elif cmd == "purge":
        unload()
    elif cmd in ("status", "load", "unload"):
        print(json.dumps(panel(cmd)))
