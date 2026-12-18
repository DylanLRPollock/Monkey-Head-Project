# Huey rc7 shared config kit

Configuration-only reproducibility checkpoint; no packages, installs, or boot changes.
Both source trees start at Linux v7.4-rc7, pinned by commit in targets.json.

- common.config holds the 9,933 symbols with identical values on both machines.
- i9.config and legion.config preserve each machine's remaining settings,
  including observed toolchain metadata. Absence from one target is not
  rewritten as an explicit disabled setting.
- The layout files preserve original config order, comments, and whitespace.
  Verification checks byte-for-byte equality before invoking Kconfig.
- i9-mei.patch is applied only to the i9 scratch checkout. It removes the
  incorrect MEI match for 7A60 and preserves 7A68.
- The separate i9 NVIDIA DKMS patch and Legion fan service are not part of this kit.

Run the offline audit from this directory:

```sh
python3 verify.py i9 --audit
python3 verify.py legion --audit
```

Optional: on the matching, currently booted baseline, use a clean scratch checkout
to repeat olddefconfig against the shared config plus target profile. Run without sudo.
Allow space for a full checkout. The source checkout is read-only to the verifier.

i9:
```sh
python3 verify.py i9 --source /path/to/i9/linux \
  --work-parent /path/to/scratch
```

Legion:
```sh
python3 verify.py legion --source /path/to/legion/linux
```

## Verification

- Both exported configs matched their recorded SHA-256 hashes.
- The shared baseline and profiles reproduce both exports byte for byte,
  including Kconfig symbol order, comments, and whitespace.
- The i9-only patch applies to the pinned Linux commit.
- Both physical machines passed the assembled V2 olddefconfig replay against
  their running baselines, with zero symbol differences.
- This does not validate kernel package builds, DKMS, installation, or boot
  from newly compiled packages. The verifier never installs anything.
