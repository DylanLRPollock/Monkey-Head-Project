#!/usr/bin/env python3
"""Reproduce a captured Huey rc7 config in a scratch checkout. Never install."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
DATA = json.loads((ROOT / "targets.json").read_text())
COMMIT = DATA["commit"]
ASSIGN = re.compile(r"(CONFIG_[A-Za-z0-9_]+)=(.*)")
DISABLED = re.compile(r"# (CONFIG_[A-Za-z0-9_]+) is not set")


def read_config(path):
    result = {}
    for line in path.read_text().splitlines():
        match = ASSIGN.fullmatch(line)
        if match:
            key, value = match.groups()
        elif (match := DISABLED.fullmatch(line)):
            key, value = match[1], "n"
        else:
            continue
        if key in result:
            raise ValueError(f"Duplicate symbol: {key}")
        result[key] = value
    return result


def canonical(values):
    return "".join(
        f"# {key} is not set\n" if value == "n" else f"{key}={value}\n"
        for key, value in sorted(values.items())
    ).encode()


def assemble(target, values):
    """Keep the original line order, comments and whitespace for Kconfig replay."""
    layout = (ROOT / f"{target}.layout").read_bytes()
    seen = set()

    def substitute(match):
        key = match[1].decode("ascii")
        if key in seen or key not in values:
            raise ValueError(f"Duplicate or unknown layout symbol: {key}")
        seen.add(key)
        value = values[key]
        line = f"# {key} is not set" if value == "n" else f"{key}={value}"
        return line.encode("utf-8")

    result = re.sub(rb"(?m)^@(CONFIG_[A-Za-z0-9_]+)@$", substitute, layout)
    if seen != values.keys():
        raise ValueError("Layout does not cover all configured symbols.")
    return result


def print_diff(expected, actual):
    changes = [key for key in sorted(expected.keys() | actual.keys())
               if expected.get(key) != actual.get(key)]
    for key in changes:
        print(f"{key}: {expected.get(key, '<absent>')} -> {actual.get(key, '<absent>')}")
    return len(changes)


def scratch_environment():
    # Git hooks and callers can export checkout-specific overrides. Do not
    # allow those to retarget any command in the scratch checkout.
    local_names = subprocess.check_output(
        ("git", "rev-parse", "--local-env-vars"), text=True
    ).splitlines()
    env = os.environ.copy()
    for name in local_names:
        env.pop(name, None)
    return env


def run(*args, cwd=None, env=None):
    subprocess.run(args, cwd=cwd, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=DATA["targets"])
    parser.add_argument("--source", type=Path, help="Local Linux Git checkout")
    parser.add_argument("--work-parent", type=Path, default=Path.home())
    parser.add_argument("--audit", action="store_true",
                        help="Check assembled symbol digest without Git or Kconfig")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run without sudo.")
    target = DATA["targets"][args.target]
    common = read_config(ROOT / "common.config")
    overlay = read_config(ROOT / f"{args.target}.config")
    if common.keys() & overlay.keys():
        parser.error("The common config and target profile overlap.")
    expected = common | overlay
    if hashlib.sha256(canonical(expected)).hexdigest() != target["config_digest"]:
        parser.error("Assembled symbols do not match the baseline digest.")
    encoded = assemble(args.target, expected)
    if hashlib.sha256(encoded).hexdigest() != target["original_file_digest"]:
        parser.error("Reassembled config does not match the original file byte for byte.")
    print(f"{args.target}: {len(common)} shared + {len(overlay)} target symbols.", flush=True)
    if args.audit:
        return
    if not args.source:
        parser.error("Pass --source, or --audit for an offline profile check.")
    if os.uname().release != target["release"]:
        parser.error(f"Boot {target['release']} to verify on its matching baseline.")
    installed = Path(f"/boot/config-{target['release']}")
    baseline = read_config(installed)
    if print_diff(expected, baseline):
        parser.error("The packaged profile does not match the running kernel config.")
    if installed.read_bytes() != encoded:
        parser.error("Running config has the same settings but differs from the captured file bytes.")
    source = args.source.resolve(strict=True)
    parent = args.work_parent.resolve(strict=True)
    work = Path(tempfile.mkdtemp(prefix=f"huey-{args.target}-config-", dir=parent))
    clone = work / "linux"
    print(f"Scratch: {work}", flush=True)
    git_env = scratch_environment()
    run("git", "-c", "init.defaultBranch=main", "clone", "--quiet",
        "--no-hardlinks", "--no-checkout", "--", str(source), str(clone), env=git_env)
    run("git", "checkout", "--quiet", "--detach", COMMIT, cwd=clone, env=git_env)
    if target.get("patch"):
        patch = str(ROOT / target["patch"])
        run("git", "apply", "--check", patch, cwd=clone, env=git_env)
        run("git", "apply", patch, cwd=clone, env=git_env)
    config = clone / ".config"
    config.write_bytes(encoded)
    # Allow the host's native toolchain just as in the two baseline replays.
    # Reject inherited overrides that would change the output, rather than
    # writing outside the scratch tree or silently changing compilers.
    for name in ("ARCH", "CROSS_COMPILE", "KBUILD_OUTPUT", "KCONFIG_CONFIG",
                 "KCONFIG_AUTOCONFIG", "KCONFIG_AUTOHEADER", "KCONFIG_RUSTCCFG",
                 "KBUILD_KCONFIG", "KCONFIG_OVERWRITECONFIG", "MAKEFLAGS", "MFLAGS"):
        if name in os.environ:
            parser.error(f"Unset {name} and retry.")
    run("make", "-s", "olddefconfig", cwd=clone, env=git_env)
    if print_diff(expected, read_config(config)):
        parser.error("Kconfig did not reproduce the baseline; leave installed kernels unchanged.")
    print("PASS: resolved config matches the running baseline. Nothing installed.")


if __name__ == "__main__":
    main()
