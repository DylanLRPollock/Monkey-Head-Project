"""Opt-in native SSH integration on Linux; throwaway local keys and daemon."""

from __future__ import annotations

import getpass
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from huey.apps.first_light_journal import FirstLightJournal

pytestmark = pytest.mark.skipif(
    os.environ.get("HUEY_FIRST_LIGHT_REAL_SSH") != "1",
    reason="opt in to a private loopback OpenSSH daemon",
)


def keygen(path):
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)],
        check=True,
        capture_output=True,
    )
    return path.with_suffix(".pub").read_text(encoding="utf-8").strip()


def test_native_two_hop_ssh_and_pinned_host_key(tmp_path):
    sshd = shutil.which("sshd") or "/usr/sbin/sshd"
    if (
        not Path(sshd).is_file()
        or not shutil.which("ssh-keygen")
        or not shutil.which("ssh")
    ):
        pytest.skip("OpenSSH server and client tools are required")
    root = Path(__file__).resolve().parents[1]
    core = FirstLightJournal(tmp_path / "core.sqlite3", "core")
    body = FirstLightJournal(tmp_path / "body.sqlite3", "body")
    core.initialize()
    body_id = body.initialize()
    host = keygen(tmp_path / "host")
    core_public = keygen(tmp_path / "core-key")
    body_public = keygen(tmp_path / "body-key")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(mode=0o700)
    wrapper = bin_dir / "ssh"
    config_path = tmp_path / "ssh_config"
    wrapper.write_text(
        "#!/bin/sh\nexec "
        + shlex.join([shutil.which("ssh"), "-F", str(config_path)])
        + ' "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text(
        "first-light-loopback " + " ".join(host.split()[:2]) + "\n", encoding="utf-8"
    )
    config_path.write_text(
        f"""Host test-core
    IdentityFile "{tmp_path / 'core-key'}"
Host test-body
    IdentityFile "{tmp_path / 'body-key'}"
Host *
    HostName 127.0.0.1
    Port {port}
    User {getpass.getuser()}
    UserKnownHostsFile "{known_hosts}"
    HostKeyAlias first-light-loopback
    StrictHostKeyChecking yes
    IdentitiesOnly yes
""",
        encoding="utf-8",
    )
    module = [sys.executable, "-m", "huey.apps.first_light"]
    core_command = shlex.join(
        [
            "env",
            f"PATH={bin_dir}:/usr/bin:/bin",
            f"PYTHONPATH={root / 'src'}",
            *module,
            "core",
            "--pi-host",
            "test-body",
            "--body-journal-id",
            body_id,
            "--mock-model",
            "--journal",
            str(core.path),
        ]
    )
    body_command = shlex.join(
        [
            "env",
            f"PYTHONPATH={root / 'src'}",
            *module,
            "body",
            "--simulate",
            "--journal",
            str(body.path),
        ]
    )
    authorized = tmp_path / "authorized_keys"
    authorized.write_text(
        f'restrict,command="{core_command}" {core_public}\n'
        f'restrict,command="{body_command}" {body_public}\n',
        encoding="utf-8",
    )
    authorized.chmod(0o600)
    server_config = tmp_path / "sshd_config"
    # StrictModes is relaxed ONLY on this isolated throwaway server because
    # pytest's temporary directory may not satisfy sshd's account-home walk.
    # The deployed operator runbook keeps normal SSH permissions and checks.
    server_config.write_text(
        f"""ListenAddress 127.0.0.1
Port {port}
HostKey {tmp_path / 'host'}
PidFile {tmp_path / 'sshd.pid'}
AuthorizedKeysFile {authorized}
StrictModes no
UsePAM no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowUsers {getpass.getuser()}
PermitRootLogin no
LogLevel ERROR
""",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": str(root / "src"),
    }
    log_path = tmp_path / "sshd.log"
    with (
        log_path.open("wb") as log,
        subprocess.Popen(
            [sshd, "-D", "-e", "-f", str(server_config)], stdout=log, stderr=log
        ) as daemon,
    ):
        try:
            time.sleep(0.5)
            if daemon.poll() is not None:
                pytest.fail(
                    "Isolated loopback sshd did not start: " + log_path.read_text()
                )
            doctor = subprocess.run(
                [*module, "doctor", "--core-host", "test-core"],
                env=env,
                capture_output=True,
                check=True,
                timeout=15,
            )
            assert json.loads(doctor.stdout)["status"] == "preflight_passed"
            request_id = "a" * 32
            args = [
                *module,
                "console",
                "--core-host",
                "test-core",
                "--request-id",
                request_id,
                "flash first light",
            ]
            result = subprocess.run(
                args, env=env, capture_output=True, check=True, timeout=15
            )
            retry = subprocess.run(
                args, env=env, capture_output=True, check=True, timeout=15
            )
            assert json.loads(result.stdout) == json.loads(retry.stdout)
            assert json.loads(result.stdout)["simulated"] is True
            assert [
                event["stage"] for event in body.inspect(request_id)["history"]
            ] == ["claimed", "complete"]

            # Even a client-provided shell command is ignored by the
            # dedicated key's forced command; only our safe probe executes.
            marker = tmp_path / "unexpected-command"
            probe = json.dumps(
                {"version": 3, "request_id": "c" * 32, "operation": "probe"}
            )
            restricted = subprocess.run(
                [str(wrapper), "-T", "test-body", shlex.join(["touch", str(marker)])],
                input=probe.encode(),
                env=env,
                capture_output=True,
                check=True,
                timeout=15,
            )
            assert json.loads(restricted.stdout)["mode"] == "simulate"
            assert not marker.exists()
            with pytest.raises(KeyError):
                body.inspect("c" * 32)

            # Wrong host key: OpenSSH must refuse the connection. No new action.
            known_hosts.write_text(
                "first-light-loopback " + " ".join(body_public.split()[:2]) + "\n",
                encoding="utf-8",
            )
            failed = subprocess.run(
                [
                    *module,
                    "console",
                    "--core-host",
                    "test-core",
                    "--request-id",
                    "b" * 32,
                    "flash first light",
                ],
                env=env,
                capture_output=True,
                check=False,
                timeout=15,
            )
            assert failed.returncode != 0
            assert not failed.stdout
            with pytest.raises(KeyError):
                body.inspect("b" * 32)
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait(timeout=5)
