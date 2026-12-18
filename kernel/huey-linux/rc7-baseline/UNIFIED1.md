# HueyOS Unified1 baseline

Adopted on December 18, 2026, for the Huey Core i9 and Lenovo Legion Go Huey Console. Both machines booted the same `amd64` image and installed the same headers. Both GRUB configurations now default to `7.4.0-rc7-huey-unified1`, with the previous kernels retained for rollback. A normal default boot after the GRUB changes has not been separately recorded.

## Build provenance

- Linux v7.4-rc7 source commit: `0c2bc7e77f8a46125d6da37a048612fe7dd4be24`.
- Starting config: the verified i9 MEI baseline reproduced by the [rc7 config kit](README.md). Source includes the [MEI fix](i9-mei.patch) that removes the erroneous match for USB controller 8086:7a60 while preserving MEI 8086:7a68.
- Resolved config changes: enable `CONFIG_HID_LENOVO_GO=m` and set `CONFIG_LOCALVERSION="-huey-unified1"`. Native CPU tuning was not enabled.
- Debian package version: `7.4.0~rc7-1+huey1`. Built once on the i9. Transfer the original files rather than rebuilding on the Legion. Do not include the build's `linux-libc-dev` package.
- Identical packages do not imply identical initramfs or DKMS files. Those are generated locally: NVIDIA 580.196.11 with the release-specific DRM compatibility patch on the i9, and `acpi_call` for fan control on the Legion.

## Package manifest

Both package files passed SHA-256 verification on each host:

```text
cbe2397f7a2104ca6b3f040aff47c05ff444d3bb4aac455d318068756252f083  linux-image-7.4.0-rc7-huey-unified1_7.4.0~rc7-1+huey1_amd64.deb
3f1ab409d9fee35a419867613acaffe8aaf210cd843e62de7fc1cced5a8c9d02  linux-headers-7.4.0-rc7-huey-unified1_7.4.0~rc7-1+huey1_amd64.deb
```

## Validation and rollback

- **Legion:** booted with no failed systemd units. The full-speed fan service returned `0x1` as expected. Prior fallback: `7.4.0-rc7-huey-console-r2-v3pkg`.
- **i9:** booted with no failed systemd units or logged NVIDIA Xids; driver 580.196.11 detected the Tesla V100. All md RAID members were present, the Btrfs data volume mounted read-write, and xHCI and MEI bound to the correct PCI devices. Prior fallback: `7.4.0-rc7-huey-mei-test`.
- CUDA workload, suspend/resume, and other hardware were not validated as part of this rollout.
- Keep the prior boot entries and the saved GRUB defaults. For an i9 test boot, prefer manual GRUB selection: its RAID-backed GRUB environment may not clear a one-time entry.

This is the internal HueyOS baseline, not a general-purpose stable Debian kernel. No binaries are published by this record.
