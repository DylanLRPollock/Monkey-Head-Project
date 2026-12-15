"""Exercise the panel's load guard without a GPU or user services."""

import runpy
import subprocess
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND = (
    Path(__file__).resolve().parents[1]
    / "deploy/gnome-shell/huey-vram@dlrp.ca/panel-backend.py"
)


def readout(core="59 C", hbm="57 C", cards=1):
    return (
        f"Attached GPUs : {cards}\n"
        f"    GPU Current Temp : {core}\n"
        f"    Memory Current Temp : {hbm}\n"
    )


class PanelBackendTest(unittest.TestCase):
    def setUp(self):
        self.handle = runpy.run_path(str(BACKEND))["handle"]
        self.backend = self.handle.__globals__

    def test_parse_both_sensors(self):
        self.assertEqual(self.backend["temperature_pair"](readout()), (59, 57))

    def test_deny_load_when_either_sensor_is_hot_or_unavailable(self):
        scenarios = (
            readout(core="80 C"),
            readout(hbm="80 C"),
            readout(hbm="N/A"),
            readout(cards=2),
            readout(core="200 C"),
            subprocess.TimeoutExpired("nvidia-smi", 5),
            FileNotFoundError("nvidia-smi"),
        )
        for kind in ("qwen", "whisper"):
            for scenario in scenarios:
                with self.subTest(kind=kind, scenario=scenario):
                    self.backend["status"] = lambda _: {"state": "off"}
                    run = MagicMock()
                    if isinstance(scenario, Exception):
                        run.side_effect = scenario
                    else:
                        run.return_value = scenario
                    with patch.dict(self.backend, run=run):
                        result = self.handle(kind, "load")
                    self.assertEqual(result["state"], "off")
                    self.assertIn("Load paused", result["notice"])
                    run.assert_called_once_with(
                        ["/usr/bin/nvidia-smi", "-q", "-d", "TEMPERATURE"], 5
                    )

    def test_allow_load_below_cutoff(self):
        for kind, helper in (("qwen", "models.py"), ("whisper", "whisper-menu.py")):
            with self.subTest(kind=kind):
                run = MagicMock(side_effect=[readout("79 C", "79 C"), "OK"])
                status = MagicMock(side_effect=[{"state": "off"}, {"state": "on"}])
                with patch.dict(self.backend, run=run, status=status):
                    self.assertEqual(self.handle(kind, "load"), {"state": "on"})
                args = run.call_args.args[0]
                self.assertEqual(Path(args[1]).name, helper)
                self.assertEqual(args[-1], "load")

    def test_unload_is_allowed_without_telemetry(self):
        for kind in ("qwen", "whisper"):
            with self.subTest(kind=kind):
                run = MagicMock(return_value="OK")
                status = MagicMock(side_effect=[{"state": "on"}, {"state": "off"}])
                with patch.dict(self.backend, run=run, status=status):
                    self.assertEqual(self.handle(kind, "unload"), {"state": "off"})
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][-1], "unload")

    def test_start_ollama_does_not_run_load_guard_or_load_model(self):
        run = MagicMock()
        service = MagicMock()
        status = MagicMock(
            side_effect=[{"state": "unknown", "action": "start"}, {"state": "off"}]
        )
        with patch.dict(self.backend, run=run, service=service, status=status):
            self.assertEqual(self.handle("qwen", "start"), {"state": "off"})
        run.assert_not_called()
        service.assert_called_once_with("qwen", "start", "--no-block", timeout=5)

    def test_whisper_headroom_message_survives_refresh(self):
        run = MagicMock(side_effect=[readout(), "needs at least 5 GiB free"])
        status = MagicMock(side_effect=[{"state": "off"}, {"state": "off"}])
        with patch.dict(self.backend, run=run, status=status):
            reply = self.handle("whisper", "load")
        self.assertEqual(reply["notice"], "Needs at least 5 GiB free")
