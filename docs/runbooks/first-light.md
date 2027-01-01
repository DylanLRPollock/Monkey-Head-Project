# First Light: one complete Huey interaction

**Milestone:** send a typed message from the Legion Go to the i9 (Core),
let the local Walnut model interpret it, send a bounded command to the
Raspberry Pi (Body), and see a bench LED flash once. A structured response
returns to the console. The model is replaceable; it never selects a GPIO
pin, executes shell code, or controls a motor.

This is a small terminal-based proof loop. The native GTK recorder, voice,
persistent memory, HIMS network routing, and the animatronic head are not
required for this milestone. It is not a general-purpose control service.

## 1. Check the software offline

Use the same checkout on all three machines (Python 3.13). This revision uses
wire protocol version 2: update all three roles together before deployment;
unversioned requests from the first prototype are rejected without actuation.
From the checkout root:

```sh
PYTHONPATH=src python3.13 -m huey.apps.first_light demo "flash first light"
PYTHONPATH=src python3.13 -m huey.apps.first_light demo "hello"
```

Both responses include `"version": 2` and a generated 32-character
`request_id`. The first reports `"action": "pulse", "status": "complete",
"simulated": true`; the second reports `"action": "none", "status": "skipped"`.
The demo uses temporary journals, a deterministic stand-in for Walnut and
logical GPIO, not actual model inference or a physical light.

## 2. Prepare the Body bench test

Only use a known, low-voltage indicator LED, not a servo, relay, mains
device, or the monkey head's existing wiring. With the Pi powered off,
identify **BCM GPIO 22 (physical pin 15)** and a ground pin (physical pin 14).
Connect GPIO 22 through a 330-ohm resistor to the LED anode, with the LED
cathode at ground. Confirm the actual board's pinout and that this GPIO is
unused before powering it. Never apply external 5 V or 12 V to the GPIO.

The Body requires an explicit BCM pin to use hardware. Otherwise use
`--simulate`. It reuses the existing GPIOZero digital actuator and requires
a working `gpiozero` package and appropriate local GPIO permissions for
hardware mode (on Raspberry Pi OS / Debian-family systems, the distribution's
`python3-gpiozero` and suitable pin backend can be used). Do not run the whole
application as root to work around permissions.

First try a simulation, then only after checking the wiring and permissions
run the real local command on the Pi:

```sh
id=$(python3.13 -c 'import uuid; print(uuid.uuid4().hex)')
printf '{"version":2,"request_id":"%s","action":"pulse","mode":"simulate"}' "$id" |
  PYTHONPATH=src python3.13 -m huey.apps.first_light body --simulate

# Only with the verified bench LED connected; use a new ID:
id=$(python3.13 -c 'import uuid; print(uuid.uuid4().hex)')
printf '{"version":2,"request_id":"%s","action":"pulse","mode":"hardware"}' "$id" |
  PYTHONPATH=src python3.13 -m huey.apps.first_light body --pin 22
```

The second command switches the output on for half a second, turns it off,
closes the GPIO device and returns a receipt with `"simulated": false`.
The receipt confirms that the driver completed its calls, not that an LED
was visually observed. If the process is stopped with SIGTERM, SIGHUP or
Ctrl-C, it attempts to turn off and release the output. That is not a
hardware interlock: a crash, SIGKILL or power fault cannot guarantee cleanup.

## 3. Connect the three roles with restricted SSH

No new network service or router port is needed. The console uses an SSH host
alias for Core; Core uses a separate alias for Body. The client sends JSON on
stdin to a constant remote command, never a user- or model-supplied shell
command. Both connections require a verified known-host key, noninteractive
authentication and dedicated restricted keys. Use only the trusted lab network.

On the Legion, generate a separate key for the Core hop. On the i9, generate
a separate key for the Body hop. Do not overwrite existing keys or forward
your personal SSH agent. Configure aliases in each originating machine's
`~/.ssh/config`, replacing host, user and identity paths with actual values:

```text
# Legion
Host first-light-core
    HostName CORE_LAN_ADDRESS
    User CORE_USER
    IdentityFile ~/.ssh/first-light-core
    IdentitiesOnly yes

# i9
Host first-light-body
    HostName PI_LAN_ADDRESS
    User BODY_USER
    IdentityFile ~/.ssh/first-light-body
    IdentitiesOnly yes
```

On each receiving machine, use an existing low-privilege account with the
needed local permissions (GPIO on Body). Add only the corresponding new
public key to that account's `~/.ssh/authorized_keys`, prefixed with
`restrict,command="..."`. Verify the actual host-key fingerprints out of band
before trusting them. Do not add unrestricted versions of these keys.

Example **forced commands** (substitute the real absolute checkout and Python
paths; the symbolic example paths below are not installation instructions).
Body now takes a nonblocking lock beside its own journal to reject
overlapping pulses, including requests with different IDs. Use one stable
journal per Body account/device; its parent directory must be controlled by
the receiving account. An extra external lock is not required. The literal `ssh-ed25519 AAAA...` is a public-key placeholder.

```text
# i9 authorized_keys, first test with deterministic mock model
restrict,command="env PYTHONPATH=/path/to/repo/src /path/to/python3.13 -m huey.apps.first_light core --pi-host first-light-body --mock-model" ssh-ed25519 AAAA... first-light-core

# Pi authorized_keys, start with simulation
restrict,command="env PYTHONPATH=/path/to/repo/src /path/to/python3.13 -m huey.apps.first_light body --simulate" ssh-ed25519 AAAA... first-light-body
```

Use a private directory for the lock file and keep the checkout writable only
by the account owner. The force command ignores the client-provided remote
command; SSH configuration is an operator-owned prerequisite, not installed
or altered automatically by First Light. Never expose an unrestricted shell
using the dedicated keys.

On the Legion, run:

```sh
PYTHONPATH=src python3.13 -m huey.apps.first_light console \
  --core-host first-light-core "flash first light"
```

Confirm the simulated receipt. Try `"hello"` and confirm it reports skipped
and no Body action. A failed connection, invalid model output or missing
completion receipt must produce a nonzero exit and no success JSON. The console
prints its request ID to stderr *before* sending, so keep that ID if the reply
is lost. No automatic retry is made. See the state and retry rules below.

## 4. Use the real Walnut model, then the physical cue

On the i9, ensure the existing Ollama server is running locally and the
chosen model is installed. Use the existing optional Ollama client from the
project's ML environment (or install just the project's pinned Ollama client
into a dedicated environment). Change only the Core forced command, replacing
`--mock-model` with `--model qwen3.6:35b` (or the exact local model tag).
The structured-output schema contains only `pulse` and `none`. The Core
validates the response independently of the schema.

Test again with Body still simulated. Once that works and the local LED test
has succeeded, change the Pi forced command from `--simulate` to `--pin 22` and explicitly
add `--live-body` to the Core forced command. Both nodes must agree on the
mode; an accidental connection to a live Body from a simulated Core will
fail before touching GPIO. Use a **new** request ID for the live test.
Send the command again from the Legion. Observe the physical
LED turn on and off exactly once. This, plus a valid completion receipt, is
the milestone's finish line. Keep only the LED attached until the later
motion-control design is ready.

To disable network control, remove the two dedicated authorized-key entries
and leave the local GPIO disconnected. No always-on First Light daemon or
hardware installation is performed by this PR.

## 5. Inspect state and recover a lost receipt

Core and Body keep separate, private SQLite journals by default:

- Core: `~/.local/state/huey/first-light/core.sqlite3`
- Body: `~/.local/state/huey/first-light/body.sqlite3`

The journals retain the request ID, a binding hash, local model/destination or
Body mode/pin metadata, the state transitions, timestamps and final receipt; they do not store operator text or raw model
output. A hash of short predictable text is not an anonymization guarantee.
The receiving role accepts an optional local `--journal PATH` setting. Keep
the path stable, on a local filesystem controlled by that account, and backed
up with the rest of its state. Do not delete, reset, copy sideways or switch
journals while recovering a request. Replacing Body or losing its journal
also loses its replay protection. This is local at-most-once **attempt**
semantics, not a guarantee of distributed exactly-once actuation.

Use the same request ID and the same text, model, Body destination and output
mode if retrying a request after a transport failure. For example, substitute
the 32 hex digits printed by the console into:

```sh
PYTHONPATH=src python3.13 -m huey.apps.first_light status core REQUEST_ID
# On the Pi:
PYTHONPATH=src python3.13 -m huey.apps.first_light status body REQUEST_ID

# On the Legion, only with the original journals and configuration intact:
PYTHONPATH=src python3.13 -m huey.apps.first_light console \
  --core-host first-light-core --request-id REQUEST_ID "flash first light"
```

The status command is read-only; add `--journal PATH` if using a custom
path. The receipt must match the original request ID, action and mode.

| Journal | State | Meaning |
| --- | --- | --- |
| Core | deciding | No durable decision yet; do not re-decide this ID automatically. |
| Core | decision_failed | Model/validation failed before dispatch. |
| Core | skipped | No pulse requested; durable terminal receipt. |
| Core | ready | Decision committed; Body receipt not recorded, so the same ID can recover it if the original Body journal is intact. |
| Core | complete | Durable matching Body receipt; no redispatch. |
| Body | claimed | Claim committed before output; an interrupted claim is ambiguous and must not be replayed. |
| Body | uncertain | Driver or interruption failed; visual outcome unknown, never replay this ID. |
| Body | complete | Driver finished; any duplicate returns the original receipt without another pulse. |

If Core is ready but Body is claimed or uncertain, inspect the physical
output and journal; do not generate a new ID to evade replay protection.
The journal cannot guarantee an LED actually illuminated, especially after a
power failure. A request bound to different input or a simulated/hardware
mode mismatch is rejected. Keep physical movement and higher-impact outputs
out of this proof until separate safety and authorization controls exist.

## Test coverage

```sh
python3.13 -m pytest -q tests/test_first_light.py tests/test_first_light_reliability.py \
  tests/test_hardware_drivers_coverage.py
```

The automated tests exercise the real CLI entry points as three separate
processes using a local stand-in for SSH, along with malformed inputs,
invalid model responses, mismatched receipts, mode checks, a lost
acknowledgment across separate processes, durable claims after interruption,
concurrent output exclusion, private/read-only status, and a mocked GPIO
driver including interruption cleanup. Actual SSH setup, local
Ollama inference, permissions, wiring and visual confirmation remain
lab acceptance checks.
