#!/usr/bin/python3
"""Huey Console: local, push-to-record transcription for the Legion Go."""
from array import array
import math
import os
from pathlib import Path
import shutil
import struct
import signal
import subprocess
import sys
import tempfile
import time
import wave

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, GObject, Gtk  # noqa: E402

ROOT = Path.home() / ".local/opt/huey-whisper-cpp-1.9.6"
WHISPER = ROOT / "build/bin/whisper-cli"
MODEL = ROOT / "models/ggml-small.en-q5_1.bin"
MAX_RECORD = 90
MAX_TRANSCRIBE = 120


def missing_dependencies():
    missing = []
    if not shutil.which("pw-record"):
        missing.append("pw-record (Debian package pipewire-bin)")
    if not WHISPER.is_file() or not os.access(WHISPER, os.X_OK):
        missing.append(str(WHISPER))
    if not MODEL.is_file():
        missing.append(str(MODEL))
    return missing


def inspect_wav(path):
    with wave.open(str(path), "rb") as recording:
        if (recording.getnchannels(), recording.getsampwidth(),
                recording.getframerate()) != (2, 2, 48000):
            raise ValueError("Expected stereo, 48 kHz, 16-bit audio.")
        remaining = recording.getnframes()
        if remaining < 24000:
            raise ValueError("Recording was too short. Speak for at least half a second.")
        # Read the entire finalized PCM stream in chunks: the header can claim
        # frames missing on disk, and short clips can fall between GUI polls.
        clipped = False
        while remaining:
            frames = min(remaining, 24000)
            data = recording.readframes(frames)
            if len(data) != frames * 4:
                raise ValueError("Recording ended before the WAV's declared length.")
            if not clipped:
                samples = array("h", data)
                if sys.byteorder == "big":
                    samples.byteswap()
                clipped = -32768 in samples or 32767 in samples
            remaining -= frames
        return clipped


def capture_level(path):
    """Return a recent PCM peak even before the WAV header is finalized."""
    try:
        with path.open("rb") as stream:
            header = stream.read(12)
            if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                return None
            while stream.tell() < 65536:
                chunk = stream.read(8)
                if len(chunk) != 8:
                    return None
                kind, size = struct.unpack("<4sI", chunk)
                if kind == b"data":
                    start = stream.tell()
                    end = stream.seek(0, os.SEEK_END)
                    count = (end - start) // 4 * 4  # Complete stereo frames only.
                    if count <= 0:
                        return None
                    window = min(count, 48000 // 10 * 4)
                    stream.seek(start + count - window)
                    recent = stream.read(window)
                    return max(
                        (abs(sample) for (sample,) in struct.iter_unpack("<h", recent)),
                        default=0,
                    )
                stream.seek(size + (size & 1), os.SEEK_CUR)
    except (OSError, struct.error):
        return None
    return None


def meter_fraction(peak):
    """Map -60 to 0 dBFS to the visual range of the meter."""
    if peak <= 0:
        return 0.0
    return max(0.0, min(1.0, 1 + math.log10(peak / 32768) / 3))


def clean_transcript(output):
    """Keep speech, not standalone Whisper silence markers."""
    return "\n".join(
        line for line in output.splitlines() if line.strip() != "[BLANK_AUDIO]"
    ).strip()


def whisper_command(wav, output):
    return [str(WHISPER), "--no-gpu", "-m", str(MODEL), "-l", "en", "-t", "6",
            "-f", str(wav), "-otxt", "-of", str(output)]


def style(widget, *classes):
    for name in classes:
        widget.add_css_class(name)
    return widget


def label(text, *classes):
    obj = Gtk.Label(label=text, xalign=0, wrap=True, selectable=False)
    return style(obj, *classes)


def button(text, callback, height=48):
    obj = Gtk.Button(label=text)
    obj.set_size_request(-1, height)
    obj.connect("clicked", callback)
    return obj


class Console(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Huey Console",
                         default_width=445, default_height=680)
        self.phase = "idle"
        self.job = None
        self.temp = None
        self.started = self.deadline = 0.0
        self.source = 0
        self.problem_on_timeout = None
        self.problem = ""
        self.clipped = False
        self.cleared_text = None
        self.connect("close-request", self.close_console)
        self.add_css_class("huey-console")

        css = Gtk.CssProvider()
        css.load_from_data(b"""
            window.huey-console {
                background-color: #0b100d;
                color: #e6efe8;
            }
            .huey-console .huey-title {
                color: #f3fbf4;
                font-size: 34pt;
                font-weight: 700;
            }
            .huey-console .huey-kicker {
                color: #84e3a1;
                font-family: monospace;
                font-size: 11pt;
                font-weight: 700;
                letter-spacing: 2px;
            }
            .huey-console .huey-section {
                color: #b0d5b9;
                font-family: monospace;
                font-size: 11pt;
                font-weight: 700;
                letter-spacing: 1px;
            }
            .huey-console .huey-muted { color: #a3b6a8; }
            .huey-console .huey-divider {
                min-height: 1px;
                background-color: #284033;
            }
            .huey-console .huey-panel {
                padding: 14px;
                border: 1px solid #284033;
                border-radius: 12px;
                background-color: #111b15;
            }
            .huey-console button.huey-secondary {
                color: #dfece2;
                background: #18251d;
                border: 1px solid #355041;
                border-radius: 10px;
                box-shadow: none;
            }
            .huey-console button.huey-secondary:hover { background: #22372a; }
            .huey-console button.huey-secondary:active { background: #304a38; }
            .huey-console button.huey-secondary:disabled {
                color: #809287;
                background: #101913;
                border-color: #273b30;
            }
            .huey-console button.huey-action {
                font-size: 17pt;
                font-weight: 700;
                color: #082012;
                background: #77df9b;
                border: 1px solid #9feab8;
                border-radius: 14px;
                box-shadow: none;
            }
            .huey-console button.huey-action:hover { background: #95e9b1; }
            .huey-console button.huey-action:active { background: #61c885; }
            .huey-console button.huey-action.destructive-action {
                color: #fff3ee;
                background: #802d2b;
                border-color: #db736c;
            }
            .huey-console button.huey-action.destructive-action:hover {
                background: #a03835;
            }
            .huey-console button.huey-action:disabled {
                color: #b4c8b9;
                background: #203126;
                border-color: #395644;
            }
            .huey-console button:focus { outline: 2px solid #d4f7df; outline-offset: -4px; }
            .huey-console .huey-frame {
                border: 1px solid #355041;
                border-radius: 12px;
            }
            .huey-console .huey-transcript {
                color: #e6efe8;
                background-color: #101813;
                border-radius: 11px;
                font-size: 16pt;
            }
            .huey-console .huey-transcript text { background-color: #101813; }
            .huey-console .huey-transcript text selection {
                color: #f3fbf4;
                background-color: #2c6341;
            }
            .huey-console .huey-meter trough, .huey-console .huey-meter progress {
                min-height: 8px;
                border: none;
                border-radius: 5px;
                box-shadow: none;
            }
            .huey-console .huey-meter trough { background: #273d30; }
            .huey-console .huey-meter progress { background: #77df9b; }
            .huey-console .huey-meter.overload progress { background: #f6b763; }
            .huey-console .huey-level-label { font-size: 11pt; }
            .huey-console .huey-warning { color: #f6b763; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(22)
        self.set_child(box)

        top = Gtk.Box(spacing=10)
        top.append(label("HUEY  /  LOCAL", "huey-kicker"))
        top.get_first_child().set_hexpand(True)
        self.screen_button = style(
            button("Window mode", self.on_toggle_fullscreen, 44), "huey-secondary"
        )
        top.append(self.screen_button)
        box.append(top)
        box.append(style(Gtk.Separator(), "huey-divider"))
        self.connect("notify::fullscreened", self.on_fullscreen_change)
        keyboard = Gtk.EventControllerKey()
        keyboard.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keyboard.connect("key-pressed", self.on_key_pressed)
        self.add_controller(keyboard)
        box.append(label("Huey Console", "huey-title"))
        self.status = label("Ready to record", "title-4")
        box.append(self.status)
        self.detail = label("Uses the microphone selected in GNOME Sound settings.",
                            "huey-muted")
        self.detail.set_selectable(True)
        box.append(self.detail)
        self.record_button = style(button("Record", self.on_record, 72),
                                   "suggested-action", "huey-action")
        box.append(self.record_button)
        self.input_label = label("Mic idle", "huey-level-label", "huey-muted")
        self.clip_label = label(" ", "huey-level-label", "huey-warning")
        self.meter = style(Gtk.ProgressBar(), "huey-meter")
        self.meter.set_tooltip_text("Microphone peak level while recording")
        input_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        style(input_panel, "huey-panel")
        input_panel.append(self.input_label)
        input_panel.append(self.meter)
        input_panel.append(self.clip_label)
        box.append(input_panel)

        self.editor = style(Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                         accepts_tab=False,
                                         top_margin=12, bottom_margin=12,
                                         left_margin=14, right_margin=14),
                            "huey-transcript")
        self.buffer = self.editor.get_buffer()
        self.buffer.connect("changed", self.update_buttons)
        scroller = Gtk.ScrolledWindow(vexpand=True, has_frame=True,
                                      min_content_height=170,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        style(scroller, "huey-frame")
        scroller.set_child(self.editor)
        toolbar = Gtk.Box(spacing=8)
        heading = label("TRANSCRIPT", "huey-section")
        heading.set_hexpand(True)
        toolbar.append(heading)
        self.copy_button = style(button("Copy", self.on_copy), "huey-secondary")
        self.clear_button = style(button("Clear", self.on_clear), "huey-secondary")
        toolbar.append(self.copy_button)
        toolbar.append(self.clear_button)
        box.append(toolbar)
        box.append(scroller)
        box.append(label("Audio is temporary. Text stays here unless you copy it.",
                         "huey-muted"))

        missing = missing_dependencies()
        if missing:
            self.problem = "Missing: " + "; ".join(missing)
            self.show_status("Setup needed", self.problem)
        self.update_buttons()

    def on_fullscreen_change(self, *_):
        self.screen_button.set_label("Window mode" if self.is_fullscreen() else "Full screen")

    def on_toggle_fullscreen(self, *_):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def on_key_pressed(self, _controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_F11:
            self.on_toggle_fullscreen()
            return True
        if keyval == Gdk.KEY_Escape and self.is_fullscreen():
            self.unfullscreen()
            return True
        return False

    def update_meter(self):
        peak = capture_level(self.folder / "audio.wav")
        if peak is None:
            return
        clipping_now = peak >= 32767
        self.meter.set_fraction(meter_fraction(peak))
        self.input_label.set_text("Live mic level" if peak else "No mic signal yet")
        if clipping_now:
            self.meter.add_css_class("overload")
            self.note_clipping()
        else:
            self.meter.remove_css_class("overload")

    def note_clipping(self):
        if not self.clipped:
            self.clipped = True
            self.clip_label.set_text("Clipped during this take · Lower mic input")

    def show_status(self, heading, detail=None):
        self.status.set_text(heading)
        if detail is not None:
            self.detail.set_text(detail)

    def update_buttons(self, *_):
        idle = self.phase == "idle"
        recording = self.phase == "record"
        self.record_button.set_sensitive((idle or recording) and not self.problem)
        self.record_button.set_label(
            "Stop & transcribe" if recording else
            {"stopping": "Finishing recording…", "transcribe": "Transcribing…"}
            .get(self.phase, "Record"))
        self.record_button.remove_css_class("suggested-action")
        self.record_button.remove_css_class("destructive-action")
        if recording:
            self.record_button.add_css_class("destructive-action")
        else:
            self.record_button.add_css_class("suggested-action")
        has_text = self.buffer.get_char_count() > 0
        self.copy_button.set_sensitive(has_text)
        self.clear_button.set_sensitive(idle and (has_text or self.cleared_text is not None))
        self.clear_button.set_label("Undo clear" if self.cleared_text is not None else "Clear")

    def on_copy(self, *_):
        start, end = self.buffer.get_bounds()
        value = GObject.Value(str, self.buffer.get_text(start, end, False))
        self.get_clipboard().set_content(Gdk.ContentProvider.new_for_value(value))
        if self.phase == "idle":
            self.show_status("Copied", "The text is on your clipboard.")

    def on_clear(self, *_):
        if self.phase != "idle":
            return
        start, end = self.buffer.get_bounds()
        text = self.buffer.get_text(start, end, False)
        if self.cleared_text is not None:
            restore = self.cleared_text
            self.cleared_text = None
            self.buffer.set_text(restore + ("\n\n" + text if text else ""))
            self.show_status("Text restored", "Any new text was kept.")
        elif text:
            self.cleared_text = text
            self.buffer.set_text("")
            self.show_status("Transcript cleared", "Tap Undo clear to restore it.")

    @property
    def folder(self):
        return Path(self.temp.name)

    def spawn(self, argv):
        with (self.folder / "process.log").open("wb") as log:
            self.job = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT)

    def on_record(self, *_):
        if self.phase == "record":
            self.stop_record()
            return
        if self.phase != "idle" or self.problem:
            return
        try:
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            self.temp = tempfile.TemporaryDirectory(
                prefix="huey-voice-", dir=runtime or None)
            self.spawn(["pw-record", "--rate=48000", "--channels=2",
                        "--format=s16", str(self.folder / "audio.wav")])
        except OSError as exc:
            self.finish("Couldn’t start the microphone", str(exc))
            return
        self.started = time.monotonic()
        self.clipped = False
        self.meter.remove_css_class("overload")
        self.clip_label.set_text(" ")
        self.meter.set_fraction(0)
        self.input_label.set_text("Waiting for mic signal…")
        self.phase = "record"
        self.show_status("Recording · 0:00", "Tap Stop & transcribe when you’re done.")
        self.update_buttons()
        self.source = GLib.timeout_add(100, self.tick)

    def stop_record(self):
        if self.job.poll() is not None:
            # Keep the recording phase so tick reports an unexpected exit,
            # even if the partial recording happens to be a valid WAV.
            return
        self.phase = "stopping"
        self.deadline = time.monotonic() + 3
        self.job.send_signal(signal.SIGINT)
        self.show_status("Finishing recording…", "Preparing audio for local Whisper.")
        self.update_buttons()

    def log_tail(self):
        try:
            with (self.folder / "process.log").open("rb") as log:
                log.seek(max(0, log.seek(0, 2) - 2500))
                lines = log.read().decode("utf-8", "replace").strip().splitlines()
            return "\n".join(lines[-4:]) or "No error details were returned."
        except OSError:
            return "No error details were returned."

    def tick(self):
        now = time.monotonic()
        code = self.job.poll()
        if code is None:
            if self.phase == "record":
                seconds = int(now - self.started)
                if seconds >= MAX_RECORD:
                    self.stop_record()
                else:
                    self.status.set_text(f"Recording · {seconds // 60}:{seconds % 60:02d}")
                    self.update_meter()
            elif now >= self.deadline:
                self.job.kill()
                self.problem_on_timeout = self.phase
                # Keep polling until the killed process has been reaped.
            return GLib.SOURCE_CONTINUE

        timeout_phase = self.problem_on_timeout
        self.problem_on_timeout = None
        self.job = None
        if timeout_phase:
            self.finish("Timed out", "Try another recording. Previous text was kept.")
            return GLib.SOURCE_REMOVE
        if self.phase == "record":
            self.finish("Microphone stopped unexpectedly", self.log_tail())
            return GLib.SOURCE_REMOVE
        if self.phase == "stopping":
            return self.transcribe_recording(code)
        return self.finish_transcription(code)

    def transcribe_recording(self, code):
        # A requested stop can produce a valid WAV even on nonzero exit.
        try:
            wav = self.folder / "audio.wav"
            if inspect_wav(wav):
                self.note_clipping()
            self.spawn(whisper_command(wav, self.folder / "transcript"))
        except (OSError, ValueError, wave.Error, EOFError) as exc:
            self.finish("Couldn’t use that recording",
                        f"{exc or 'No complete audio.'} (recorder exit: {code})")
            return GLib.SOURCE_REMOVE
        self.phase = "transcribe"
        self.deadline = time.monotonic() + MAX_TRANSCRIBE
        self.show_status("Transcribing on this Legion…", "No audio is being sent anywhere.")
        self.update_buttons()
        return GLib.SOURCE_CONTINUE


    def finish_transcription(self, code):
        if code != 0:
            self.finish("Whisper couldn’t transcribe", self.log_tail())
            return GLib.SOURCE_REMOVE
        try:
            output = (self.folder / "transcript.txt").read_text(encoding="utf-8")
            result = clean_transcript(output)
        except (OSError, UnicodeError) as exc:
            self.finish("Couldn’t read the transcript", str(exc))
            return GLib.SOURCE_REMOVE
        if result:
            text = ("\n\n" if self.buffer.get_char_count() else "") + result
            self.buffer.insert(self.buffer.get_end_iter(), text)
            self.editor.scroll_to_iter(self.buffer.get_end_iter(), 0.1, False, 0, 0)
            self.finish("Ready to review", "Edit or copy the text. New takes append below it.")
        else:
            self.finish("No speech detected", "Check the input level and try again.")
        return GLib.SOURCE_REMOVE

    def finish(self, heading, detail):
        self.source = 0
        if self.temp:
            self.temp.cleanup()
            self.temp = None
        self.phase = "idle"
        self.meter.remove_css_class("overload")
        self.meter.set_fraction(0)
        self.input_label.set_text("Mic idle")
        self.show_status(heading, detail)
        self.update_buttons()

    def close_console(self, *_):
        if self.source:
            GLib.source_remove(self.source)
        if self.job:
            self.job.kill()
            self.job.wait()
        if self.temp:
            self.temp.cleanup()
        return False


def main():
    if sys.argv[1:] == ["--check"]:
        missing = missing_dependencies()
        if missing:
            print("Missing:\n  " + "\n  ".join(missing), file=sys.stderr)
            return 1
        print(f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}, "
              "pw-record, Whisper, and the model were found.")
        return 0
    app = Gtk.Application(application_id="ca.dlrp.HueyConsole")

    def activate(app):
        window = app.get_active_window()
        if window is None:
            window = Console(app)
            window.fullscreen()
        window.present()
        window.record_button.grab_focus()

    app.connect("activate", activate)
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
