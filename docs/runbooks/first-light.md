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

Use the same checkout on all three machines (Python 3.13). From its root:

```sh
PYTHONPATH=src python3.13 -m huey.apps.first_light demo "flash first light"
PYTHONPATH=src python3.13 -m huey.apps.first_light demo "hello"
```

The first response is `{"action": "pulse", "status": "complete", "simulated":
true}` and the second reports `{"action": "none", "status": "skipped"}`.
The demo uses a deterministic stand-in for Walnut and logical GPIO, not actual
model inference or a physical light.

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
printf '%s' '{"action":"pulse"}' |
  PYTHONPATH=src python3.13 -m huey.apps.first_light body --simulate

# Only with the verified bench LED connected:
printf '%s' '{"action":"pulse"}' |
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
Use an account-owned lock file in a private writable directory on the Pi to
reject overlapping pulses. It must already have an accessible parent
directory. The literal `ssh-ed25519 AAAA...` is a public-key placeholder.

```text
# i9 authorized_keys, first test with deterministic mock model
restrict,command="env PYTHONPATH=/path/to/repo/src /path/to/python3.13 -m huey.apps.first_light core --pi-host first-light-body --mock-model" ssh-ed25519 AAAA... first-light-core

# Pi authorized_keys, start with simulation
restrict,command="flock -n /path/to/private/first-light.lock env PYTHONPATH=/path/to/repo/src /path/to/python3.13 -m huey.apps.first_light body --simulate" ssh-ed25519 AAAA... first-light-body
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
completion receipt must produce a nonzero exit and no success JSON; inspect
the appropriate host locally to troubleshoot. No automatic retry is made:
a lost SSH response does not establish whether a pulse already occurred.

## 4. Use the real Walnut model, then the physical cue

On the i9, ensure the existing Ollama server is running locally and the
chosen model is installed. Use the existing optional Ollama client from the
project's ML environment (or install just the project's pinned Ollama client
into a dedicated environment). Change only the Core forced command, replacing
`--mock-model` with `--model qwen3.6:35b` (or the exact local model tag).
The structured-output schema contains only `pulse` and `none`. The Core
validates the response independently of the schema.

Test again with Body still simulated. Once that works and the local LED test
has succeeded, change only the Pi forced command from `--simulate` to
`--pin 22`. Send the command again from the Legion. Observe the physical
LED turn on and off exactly once. This, plus a valid completion receipt, is
the milestone's finish line. Keep only the LED attached until the later
motion-control design is ready.

To disable network control, remove the two dedicated authorized-key entries
and leave the local GPIO disconnected. No always-on First Light daemon or
hardware installation is performed by this PR.

## Test coverage

```sh
python3.13 -m pytest -q tests/test_first_light.py tests/test_hardware_drivers_coverage.py
```

The automated tests exercise the real CLI entry points as three separate
processes using a local stand-in for SSH, along with malformed inputs,
invalid model responses, transport failures, receipt validation, and a
mocked GPIO driver including interruption cleanup. Actual SSH setup, local
Ollama inference, permissions, wiring and visual confirmation remain
lab acceptance checks.
