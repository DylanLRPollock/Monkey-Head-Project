<h1 align="center">Monkey-Head-Project</h1>

<p align="center">
  <img src="src/huey/memory/PNG/Monkey-Head-Project-New.png" alt="Monkey-Head-Project artwork" width="40%">
</p>

<p align="center"><strong>Breathing new life into old tech.</strong></p>

[Try a component](#try-a-component) · [Current lab](#current-lab) · [Honeycomb storage](#honeycomb-storage) · [Master Plan V223](master-plan-v223.json) · [Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki) · [Releases](https://github.com/DylanLRPollock/Monkey-Head-Project/releases) · [dlrp.ca](https://www.dlrp.ca)

The **Monkey-Head-Project** is an effort to build **Huey**, a local-first AI system with a physical body, using hardware we can test, repair and repurpose. **HueyOS** is the Debian-based software and integration layer. The monkey head is one part of Huey, alongside the operator console, local model service, and records that should outlast any one model.

The project has three equal tracks: **hardware, software, and documentation**. Each has its own tests and milestones. A working part is not proof that the whole system works.

## What works today

*Lab snapshot: December 18, 2026.*

| Component | What has been shown | What has not |
| --- | --- | --- |
| **Unified1 kernel** | The same kernel image and headers boot on the i9 and Legion Go and are their lab defaults. Initramfs and machine-specific DKMS modules are built per host. | A stable kernel release or support for arbitrary hardware. |
| **Huey Console** | The Legion's built-in mic can capture speech, transcribe it locally with CPU-only whisper.cpp, and put the result in an editable GTK 4 window. | The recorder does not send transcripts or connect to HueyOS services. |
| **Local compute** | The i9's V100 has run local inference, embedding retrieval and media workloads. Transcription and voice have been exercised separately. | An end-to-end client-to-core workflow, independent failover, or a production multi-node system. |
| **Hardware inputs** | An Arduino Uno has reported button events from a YK04 receiver over USB. | Reliable tap and hold behavior across repeated tests, or integration with Huey Console. |

## Try a component

- **Console:** Follow the [Huey Console setup](tools/huey-console/README.md) for the local recorder. Once installed, record a short sentence and edit the result. No HueyOS service or GPU is needed; the local transcript editor does not save its contents on exit.
- **Kernel:** The [Unified1 prerelease](https://github.com/DylanLRPollock/Monkey-Head-Project/releases/tag/hueyos-unified1) includes Debian kernel packages, matching source and checksums. It is a Linux 7.4 release-candidate lab build, not a full HueyOS installer. Read the release notes and use the [upgrade and rollback runbook](docs/runbooks/huey-kernel-upgrade.md) for its preflight and recovery guidance. The runbook's original workstation profile is historical; use the prerelease notes for Unified1's supported lab setup.
- **Python:** The project package is `hueyos`, with source under [`src/huey`](src/huey). Python **3.13** is the supported package runtime; the native GTK recorder has its own setup. Start with [`pyproject.toml`](pyproject.toml) and `make help` for install and test targets. Optional model and desktop tooling is not needed for the headless package. If using upstream PyGPT, keep it in a separate virtual environment and use [its pinned requirements](requirements-pygpt.txt), not the HueyOS constraints.
- **Contributing:** Report the host, OS, kernel or Python version, exact reproduction steps, and the result you expected. Consult [GitHub Actions](https://github.com/DylanLRPollock/Monkey-Head-Project/actions) for current checks rather than relying on old coverage numbers.

## Current lab

| Hardware | Role | Status |
| --- | --- | --- |
| **i9 workstation** | Personal daily driver, fixed hardware bench and initial HueyOS service host | Debian 13 Trixie; Core i9-12900K, 16 GiB RAM, Intel UHD 770 for display, and one Tesla V100 PCIe 32 GiB for compute. System storage uses Optane RAID10, home storage uses mirrored SSDs, and bulk storage uses a 2 × 10 TB Btrfs mirror. |
| **Lenovo Legion Go** | Portable Huey Console | Debian Forky; built-in touch display and microphone. It can leave the bench without becoming the only holder of Core state. That reconnect behavior remains to be tested. |
| **Commodore 64 case and keyboard** | Candidate physical operator interface | Original case and keyboard, a BMC64 interface board and Raspberry Pi hardware are on hand. First prove that the original keys can reach Huey as keyboard input before mounting anything. |
| **Deep Archive** | Candidate off-peak bulk storage | A Dell PowerEdge R710 and a pool of 2 TB SAS disks awaiting qualification. The archive is not deployed and is not intended to be continuously available. |
| **Huey V4 body** | Physical embodiment | The rolling audio base and salvaged WowWee head mechanisms are a separate build track. Mounting, wiring and safe actuation still need qualification. |

The bench is where parts connect and get tested. It is not where every Huey service must live. The i9 currently hosts both the bench and the first Core services; switching it off is not the same as closing the Legion client. Briefcase remains a spare, the iMac is unassigned, and additional Farm compute is not required for the first milestone.

See the [dated lab and Core note](docs/architecture/current-lab-and-core.md) for the previous layout and its acceptance checks. Its wired link and four-button plan are earlier proposals. The next client-to-core test can use the existing network; it does not depend on dedicated Ethernet or the remote.

The December i9 GPU baseline is NVIDIA **580.196.11** with CUDA Toolkit **12.9.86**. The [earlier V100 verification note](docs/hardware/tesla-v100-nvidia-driver-baseline.md) explains how to check the driver and toolkit separately.

## How the pieces fit

- **Core** is the intended boundary for durable state, model requests and tool permissions. The **Walnut** is the replaceable model service. The model may propose an action; it does not authorize that action.
- **Banana Brain** supplies scheduling and resource-management foundations. [Its design](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Banana-Brain) separates workload scheduling from the GUI and from any fixed mapping of citizens or districts to accelerators.
- **HIMS** is the proposed messaging architecture. Local logs, mailbox components and transport-independent envelopes exist, but they do not constitute a deployed, authenticated network.
- **The Rock** is the intended durable record store. Neither a local file index nor a mirrored volume alone establishes recoverability, authorization or independent failover.

### Honeycomb storage

[HoneycombStorage](src/huey/honeycomb_storage.py) stores structured records as JSON files grouped into combs and cells. [HoneycombIndex](src/huey/honeycomb_index.py) adds content-aware indexing and can catalogue a file by path. The separate [HoneycombStore](src/huey/storage/honeycomb.py) prototype holds records in memory and can describe replica placement; it does not move data between machines.

The [draft placement planner](https://github.com/DylanLRPollock/Monkey-Head-Project/pull/1041) treats changeability, copy requirements, and access needs as separate decisions. Fast access need not mean a single copy, and two copies on one host are not independent. The planner does not copy files, enforce immutability, or verify backups. The Deep Archive's scheduled offline periods are a future placement and recovery consideration, not a configured policy. A Btrfs mirror is useful, but it is not a substitute for a tested independent backup.

## Next milestones

1. **Hardware:** Qualify one reliable bench input on the i9 while the Legion is disconnected. Confirm repeated presses before relying on tap versus hold. Keep body motion, wiring and independent safe-stop tests separate from input and display experiments.
2. **Software:** Send one typed request from the Legion to Core over the existing network. Retrieve a known record, close the Console, then reconnect and verify the record and its provenance. Show a clear offline state when Core cannot be reached. Test model replacement after this path is repeatable.
3. **Documentation:** Record the exact versions, what each test demonstrated, and what still needs work. Keep the live lab snapshot separate from long-term design proposals.

## Design and governance

[Master Plan V223](master-plan-v223.json) is a **proposed, versioned design baseline**, not a live lab inventory. It describes bounded Pebble identities, logical districts, a shared replaceable model service, and a proposed node interface. Those roles do not map one-to-one to machines or GPUs.

The [RC1.3 constitutional design](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Constitution-and-Governance) remains **proposed and unratified**. Simulated votes, model-generated roles and messages do not confer authority. Dylan L.R. Pollock approves changes to project canon. Consult the [dated security risk register](docs/security/current-risk-register-2026-11-03.md) for recorded gaps; it is not a security certification. Physical safety, operating-system permissions, and human authorization remain separate.

## License

The project package declares **GPL-3.0-only**. See [LICENSE](LICENSE) and the applicable terms for individual third-party components, models and assets.
