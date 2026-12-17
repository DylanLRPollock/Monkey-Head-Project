"""Exercise the capture/stop boundary without a display or microphone."""

import runpy
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def write_wave(path, *, rate=48000, channels=2, frames=48000):
    with wave.open(str(path), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(b"\x00\x00" * channels * frames)


class ConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # GTK is only needed for the app window; stub imports for headless tests.
        modules = {
            "gi": SimpleNamespace(require_version=Mock()),
            "gi.repository": SimpleNamespace(
                Gdk=SimpleNamespace(KEY_Escape=1, KEY_F11=2),
                GLib=SimpleNamespace(SOURCE_CONTINUE=True, SOURCE_REMOVE=False),
                GObject=None,
                Gtk=SimpleNamespace(ApplicationWindow=object),
            ),
        }
        with patch.dict(sys.modules, modules):
            cls.app = runpy.run_path(Path(__file__).with_name("huey-console.py"))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.wav = self.folder / "audio.wav"
        self.console = self.app["Console"].__new__(self.app["Console"])
        self.console.temp = self.tmp
        self.console.spawn = Mock()
        self.console.finish = Mock()
        self.console.show_status = Mock()
        self.console.update_buttons = Mock()
        self.console.clipped = False
        self.console.meter = Mock()
        self.console.input_label = Mock()
        self.console.clip_label = Mock()
        self.console.cleared_text = None

    def stopped_recorder(self, returncode):
        self.console.phase = "stopping"
        self.console.job = Mock()
        self.console.job.poll.return_value = returncode
        self.console.problem_on_timeout = None

    def test_valid_wave_from_nonzero_recorder_launches_whisper(self):
        write_wave(self.wav)
        self.stopped_recorder(1)
        self.assertTrue(self.console.tick())
        command = self.console.spawn.call_args.args[0]
        self.assertIn("--no-gpu", command)
        self.assertEqual(command[command.index("-f") + 1], str(self.wav))
        self.assertEqual(self.console.phase, "transcribe")

    def test_short_wave_is_rejected_even_if_recorder_exits_zero(self):
        write_wave(self.wav, frames=400)
        self.stopped_recorder(0)
        self.assertFalse(self.console.tick())
        self.console.spawn.assert_not_called()
        self.assertIn("too short", self.console.finish.call_args.args[1])

    def test_truncated_wave_after_minimum_length_does_not_start_whisper(self):
        write_wave(self.wav)
        self.wav.write_bytes(self.wav.read_bytes()[:-4])
        self.stopped_recorder(0)
        self.assertFalse(self.console.tick())
        self.console.spawn.assert_not_called()
        self.assertIn("declared length", self.console.finish.call_args.args[1])

    def test_final_scan_flags_clipping_even_if_no_poll_saw_it(self):
        write_wave(self.wav)
        audio = self.wav.read_bytes()
        self.wav.write_bytes(audio[:-4] + struct.pack("<hh", 32767, 0))
        self.stopped_recorder(0)
        self.assertTrue(self.console.tick())
        self.assertTrue(self.console.clipped)
        self.console.clip_label.set_text.assert_called_once()
        self.console.meter.add_css_class.assert_not_called()

    def test_stop_does_not_accept_recorder_already_exited(self):
        write_wave(self.wav)
        self.stopped_recorder(1)
        self.console.phase = "record"
        self.console.log_tail = Mock(return_value="Device disconnected")
        self.console.stop_record()
        self.console.job.send_signal.assert_not_called()
        self.assertEqual(self.console.phase, "record")
        self.assertFalse(self.console.tick())
        self.console.spawn.assert_not_called()
        self.console.finish.assert_called_once_with(
            "Microphone stopped unexpectedly", "Device disconnected"
        )

    def test_exactly_half_a_second_of_pcm_is_accepted(self):
        write_wave(self.wav, frames=24000)
        self.assertFalse(self.app["inspect_wav"](self.wav))

    def test_bad_format_is_rejected(self):
        write_wave(self.wav, rate=16000, channels=1)
        with self.assertRaisesRegex(ValueError, "Expected stereo"):
            self.app["inspect_wav"](self.wav)

    def test_capture_failure_before_stop_does_not_start_whisper(self):
        write_wave(self.wav)
        self.stopped_recorder(1)
        self.console.phase = "record"
        self.console.log_tail = Mock(return_value="Device disconnected")
        self.assertFalse(self.console.tick())
        self.console.spawn.assert_not_called()
        self.console.finish.assert_called_once_with(
            "Microphone stopped unexpectedly", "Device disconnected"
        )

    def test_temporary_audio_is_deleted_after_completion(self):
        write_wave(self.wav)
        app_class = self.app["Console"]
        app_class.finish(self.console, "Ready", "Done")
        self.assertFalse(self.wav.exists())
        self.assertEqual(self.console.phase, "idle")

    def test_meter_reads_samples_before_data_length_is_finalized(self):
        write_wave(self.wav)
        header = self.wav.read_bytes()[:36]
        raw = b"data" + struct.pack("<I", 0) + struct.pack("<hh", -32768, 1024)
        self.wav.write_bytes(header + raw)
        self.assertEqual(self.app["capture_level"](self.wav), 32768)
        self.console.update_meter()
        self.console.meter.set_fraction.assert_called_once_with(1.0)
        self.console.clip_label.set_text.assert_called_once_with(
            "Clipped during this take · Lower mic input"
        )

        self.wav.write_bytes(header + b"data" + struct.pack("<Ihh", 0, 2048, -2048))
        self.console.update_meter()
        self.console.meter.remove_css_class.assert_called_once_with("overload")
        self.assertLess(self.console.meter.set_fraction.call_args.args[0], 1.0)
        self.console.clip_label.set_text.assert_called_once()

    def test_meter_waits_for_a_complete_frame(self):
        self.wav.write_bytes(b"RIFF\x00\x00\x00\x00WAVEdata\x00\x00\x00\x00\x00")
        self.assertIsNone(self.app["capture_level"](self.wav))

    def test_escape_leaves_fullscreen(self):
        self.console.is_fullscreen = Mock(return_value=True)
        self.console.unfullscreen = Mock()
        self.assertTrue(self.console.on_key_pressed(None, 1, 0, 0))
        self.console.unfullscreen.assert_called_once_with()

    def test_blank_audio_is_not_reported_as_a_transcript(self):
        clean = self.app["clean_transcript"]
        self.assertEqual(clean(" [BLANK_AUDIO]\n"), "")
        self.assertEqual(clean("[BLANK_AUDIO]\nTesting, one, two.\n"), "Testing, one, two.")

    def test_undo_clear_restores_old_text_without_erasing_new_text(self):
        self.console.phase = "idle"
        buffer = self.console.buffer = Mock()
        buffer.get_bounds.return_value = (None, None)
        buffer.get_text.return_value = "first take"
        self.console.on_clear()
        buffer.set_text.assert_called_once_with("")
        self.assertEqual(self.console.cleared_text, "first take")

        buffer.get_text.return_value = "new take"
        self.console.on_clear()
        buffer.set_text.assert_called_with("first take\n\nnew take")
        self.assertIsNone(self.console.cleared_text)

    def test_clear_leaves_transcript_untouched_during_recording(self):
        self.console.phase = "record"
        self.console.buffer = Mock()
        self.console.on_clear()
        self.console.buffer.set_text.assert_not_called()
