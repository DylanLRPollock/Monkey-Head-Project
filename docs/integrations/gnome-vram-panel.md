# Huey VRAM for GNOME 48

The [Huey VRAM extension](https://github.com/DylanLRPollock/Monkey-Head-Project/tree/main/deploy/gnome-shell/huey-vram@dlrp.ca)
is an optional workstation component, not a system service or a project-wide
GPU requirement. Its green eight-segment bar shows the share of VRAM used. The
dropdown shows exact capacity, V100 core and HBM temperatures, local Qwen and
Whisper switches, and an EmbeddingGemma readout when the model is resident.

## Install for your user

The panel layout was verified on Debian with GNOME Shell 48.7 and one Tesla
V100 PCIe 32 GiB. It requires GNOME Shell 48, Python 3, GNU `timeout`, and NVIDIA's
`nvidia-smi`. It expects **one NVIDIA card** for temperature readings; it does not
aggregate multiple GPUs.

From the repository root, run this **without sudo**. It refuses to overwrite an
existing Huey VRAM installation.

```bash
(
  set -eu
  uuid=huey-vram@dlrp.ca
  parent="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions"
  mkdir -p -- "$parent"
  src="deploy/gnome-shell/$uuid"
  test -r "$src/metadata.json"
  mkdir -- "$parent/$uuid"
  cp -- "$src"/{metadata.json,extension.js,panel-backend.py,models.py,whisper-menu.py} \
    "$parent/$uuid/"
)
```

Save your work and sign out and back in so GNOME discovers the extension. Then run
`gnome-extensions enable huey-vram@dlrp.ca`. To turn it off, run
`gnome-extensions disable huey-vram@dlrp.ca`. To replace an existing local build,
disable it and move the entire extension directory out of `extensions/` as a
backup before installing. To roll back, disable the new build, move its directory
out of the way, restore the backup and sign in again.

## Optional local model controls

- **Qwen 35B** expects Ollama on `127.0.0.1:11434` and an already installed
  `qwen3.6:35b`. **Start Ollama** starts the existing `ollama.service` user unit
  without loading a model. The switch preloads Qwen at 8,192 context or releases
  it. It never pulls a model. EmbeddingGemma is read-only.
- **Whisper large-v3** expects the existing `huey-whisper.service` user unit and
  a compatible worker at `~/.local/share/huey/whisper-worker/worker.py` with
  `status` and graceful `unload` commands. The switch checks for 5 GiB free
  before starting the worker. This extension does not install the worker,
  download weights, or change the cockpit's recording or auto-send settings.
  Without the worker, the VRAM and temperature readouts still work.

## Temperature policy

Core is the processing chip. HBM is the high-bandwidth memory on the GPU
package. Either can be hotter, so either reaching **75°C** shows an amber warning.
The panel shows red at **80°C** and refuses **new loads from its Qwen and Whisper
switches** when either sensor is at or above 80°C or cannot be read. Unloading is
still available. These are conservative workstation thresholds, not hardware
limits. The panel does **not** stop ongoing inference, cut GPU power, or block
loads started by other applications. It does not replace directed airflow
through the V100 heatsink.

To inspect both sensors without stressing the card:

```bash
timeout -k 1s 5s nvidia-smi -q -d TEMPERATURE
```

Thermal behavior is tested with mocked sensor readings. Do not heat up the GPU
to test the cutoff.

```bash
python3 -m unittest discover -s tests -p 'test_huey_vram_panel.py'
```
