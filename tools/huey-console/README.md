# Huey Console

Native GTK 4 recorder and transcript editor for the Legion Go on Debian Forky.
Tap **Record**, speak, then tap **Stop & transcribe**. Use **Copy** beside the transcript heading to move text to another app. New takes
append. **Clear** empties the editor, and **Undo clear** restores the last cleared
text without replacing any text added since. Closing the app discards both.

The window opens full screen at the display's current size and orientation.
Tap **Window mode**, or use **Escape** or **F11**, to leave full screen. The
live microphone meter turns amber only at a clipped peak. A separate warning
stays visible through the end of that take. If speech clips, lower the input
level in GNOME Sound settings and record again at your usual distance.

Audio is handled locally and normally removed after each take. This prototype
does not connect to Huey Core, use PyGPT, send transcripts, or replace the OS.
The built-in Legion mic has been tested. Choose the active mic in GNOME
**Settings → Sound → Input** before opening the recorder.

## Run

Use Debian's system Python so it can see the installed GTK bindings:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 pipewire-bin
/usr/bin/python3 tools/huey-console/huey-console.py --check
/usr/bin/python3 tools/huey-console/huey-console.py
```

The check expects the whisper.cpp CLI and the pinned English model at the paths
created below. If those already exist and the check passes, skip the setup.
No extra Python environment or GPU backend is required.

### First-time local Whisper setup

Run on the Legion. The network is used only to install dependencies and
download the source and model. Do not run the next block over a working
installation at the same path.

```bash
sudo apt install ca-certificates cmake curl git build-essential
(
  set -euo pipefail
  root="$HOME/.local/opt/huey-whisper-cpp-1.9.6"
  if [[ -e "$root" || -L "$root" ]]; then
    printf 'Already exists: %s\n' "$root"
    exit 1
  fi
  mkdir -p "$(dirname "$root")"
  git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp.git "$root"
  cd "$root"
  cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_TESTS=OFF
  cmake --build build --parallel 4 --target whisper-cli
  model=models/ggml-small.en-q5_1.bin
  curl --fail --location --retry 2 -o "$model.part" \
    https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.en-q5_1.bin
  printf '%s  %s\n' bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30 \
    "$model.part" | sha256sum -c -
  mv -- "$model.part" "$model"
  ./build/bin/whisper-cli --no-gpu -m "$model" -f samples/jfk.wav -l en -t 6
)
```

## Verify

- Automated regression tests (no GTK display, microphone, network, or model):
  `python3 -m unittest discover -s tools/huey-console -p 'test_*.py'`.
- On the Legion, record a short sentence and check that text appears. Edit it,
  record another sentence, and confirm it appends without replacing your edits.
- Capture uses 48 kHz stereo PCM, matching the successful Legion test.
  whisper.cpp converts it during decoding. The app checks for usable audio
  after an intentional stop, even if the recorder returns a nonzero code.

On the Legion, also check that the app fills the portrait display and that
the meter responds while speaking. Keep network requests, model controls and
external displays out of the recorder until the local experience is reliable.
