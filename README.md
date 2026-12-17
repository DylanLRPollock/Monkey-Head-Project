<h1 align="center">Monkey-Head-Project</h1>

<p align="center">
  <img src="src/huey/memory/PNG/Monkey-Head-Project-New.png" alt="Monkey-Head-Project" width="40%">
</p>

<p align="center"><strong>Breathing new life into old tech.</strong></p>

<p align="center">
  <img alt="Master Plan V223 proposed" src="https://img.shields.io/badge/master%20plan-V223%20proposed-5b2c83">
  <img alt="Human review required" src="https://img.shields.io/badge/status-human%20review%20required-d97706">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776ab">
  <img alt="NVIDIA R580 workstation baseline" src="https://img.shields.io/badge/NVIDIA%20lab-580.196.11-76b900">
  <img alt="GPL-3.0" src="https://img.shields.io/badge/code-GPL--3.0-blue">
  <img alt="Updated 2026-12-17" src="https://img.shields.io/badge/updated-2026--12--17-555555">
</p>

> [!IMPORTANT]
> **[Current lab and core direction](docs/architecture/current-lab-and-core.md) (December 17, 2026)** updates the near-term host roles. [Master Plan V223](master-plan-v223.json) is the proposed November baseline, not a live hardware inventory. The i9 is the first designated core host; independent operation with the i9 off remains a future acceptance test. RC1.3 remains proposed and unratified.

[Master Plan V223](master-plan-v223.json) · [GitHub Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki) · [Releases](https://github.com/DylanLRPollock/Monkey-Head-Project/releases) · [Issues](https://github.com/DylanLRPollock/Monkey-Head-Project/issues) · [Official website](https://www.dlrp.ca)

## Project Definition

The **Monkey-Head-Project** is the long-running umbrella project through which **HueyOS** and **Huey** are designed, built, documented, tested, and evolved.

**HueyOS is a modular, offline-first, distributed computing system**, not one computer, one GPU, a single LLM, or the workstation used to access it. Huey is the envisioned **physically embodied, constitutionally bounded collective** spanning model-serving, persistent identities, distinct Pebble contexts, messaging, governance, scheduling, and optional robotic interfaces. Those capabilities are at different stages of research and implementation; a functioning workstation is not evidence of an operating constitutional collective.

**“Breathing new life into old tech”** means reusing technology when it still provides demonstrable value. Hardware age alone is neither a reason to discard a component nor a reason to base the whole architecture on it. Support horizon, energy consumption, performance, cost, reliability, safety and repairability determine appropriate roles.

Our design principles are:

- **Interface independence:** the operator client should be able to disconnect without losing core state. Operating with the i9 itself switched off is a separate future requirement.
- **Replaceable compute:** GPUs, CPU platforms, LLM backends and model sizes are selected by workload measurements, not locked to the existing Tesla V100.
- **Local-first operation:** core functions should be able to operate without mandatory cloud services; a temporary all-in-one lab build remains useful but is not a resilient deployment.
- **Bounded collective:** independent Pebble identities and authorization boundaries can share a model service without sharing private state or sovereign authority.
- **Embodied and safe:** perception, actuation and physical safety are separate, explicit responsibilities; emergency control cannot depend on LLM output.
- **Evidence before claims:** distinguish research, user-reported lab observations, tested behavior, approved design decisions, and completed systems.

## System Architecture

Physical nodes, logical services, and proposed constitutional districts are separate. A host can perform more than one role; no GPU or node automatically constitutes a district or citizen.

| Component | Responsibility | Status |
| --- | --- | --- |
| **HueyOS core** | Keep durable project state, dispatch model requests, and enforce tool permissions | The i9 is the first designated host and remains the lab workstation. Standalone core integration and recovery are not qualified. |
| **Operator interface** | Talk to Huey, review transcripts, and request allowed actions | Lenovo Legion Go is the dedicated station. Portrait controls and automatic external-display handling are design targets. |
| **Model and compute** | Run replaceable model backends and auxiliary workloads | One PCIe Tesla V100 on the i9 supports demonstrated local workloads. Additional compute is deferred. |
| **State and storage** | Persist authorized records, job state, and recoverable backups | Local retrieval and job persistence are foundations, not a qualified Rock or independent failover system. |
| **Embodiment** | Handle the physical head, sensors, and motion independently of the console | V4 is in development. Safe autonomous operation has not been established. |

The **Walnut** is the replaceable model-serving engine; the **Rock** is the intended durable record store; **HIMS** is the proposed messaging and authorization architecture; **Banana Brain** provides scheduling foundations. The **Farm** is optional future compute infrastructure, not a prerequisite for the first client-to-core milestone.

Closing the Legion client should not interrupt core services or erase core-owned history. Turning off the i9 is different: it stops the services it hosts. A future independently powered setup must demonstrate recovery and service continuity before the project claims it can operate with the i9 off.

See [the dated architecture note](docs/architecture/current-lab-and-core.md) for the desk layout, hardware classifications, and acceptance checks.

### Node contract and scheduling

V223 proposes a versioned node interface (working namespace **`huey.node.v1`**, **not an existing public API**) for identity-bound enrollment, capability advertisement, health/heartbeats, bounded work leases, checkpoints, result submission, cancellation and recovery. Banana Brain should schedule by measured capabilities, task priority, authorization, thermal headroom, model placement and fair compute budgets—not a fixed one-district-per-GPU mapping. Start with **simulated nodes on the i9**, then qualify a separate host.

**An Interface Node requests and observes; HueyOS core authorizes and coordinates.** A Console cannot bypass citizenship protections, rewrite signed votes, directly modify private vaults or override physical safety systems.

## Huey V4 Embodiment

**Huey V4** remains the active physical embodiment project, assembled from salvaged and reworked parts spanning earlier generations. **The body is not synonymous with HueyOS's core**, and the V223 node architecture does not require a particular workstation to remain physically attached to it.

### Rolling Audio Base

The reported V4 direction uses a salvaged rolling wooden base on **four 3-inch casters**, three speaker housings with **four speakers**, and a previously tested marine-grade amplifier. Metallic silver with purple/black accents remains the documented finish direction. Current assembly, wiring and paint status need a dated reinspection.

### Compute Midsection

The historical V4 plan uses a modified **Thermaltake Mozart** chassis, mounted on its left side and backwards on a bolted wooden interface. Earlier iterations described the **i9/Z790 workstation** as the local Brain in this midsection. That was a permanent mounting proposal. The i9 is now the initial core host and lab workstation; the body does not need to house it.

### Animatronic Head

The head is a planned hybrid rebuild using parts from **two 2005 WowWee animatronic monkey heads**, preserving useful original mechanics and pursuing Arduino-class control. Final V4 mounting, safe actuation, and integrated testing are unverified. A possible hand/arm remains a future optional experiment. Hardware interlocks and safe-stop behavior are required independently of Huey Console, HIMS and Walnut.

## Compute and Hardware Direction

No future compute platform or accelerator purchase is required for the first core milestone. The existing i9 and V100 are the starting point, not a procurement template.

| Area | December i9 lab baseline |
| --- | --- |
| **CPU / motherboard** | Intel **Core i9-12900K**, ASUS **TUF Z790-PLUS WIFI** (DDR5) |
| **OS / display** | Debian 13 **Trixie**, GNOME; Intel **UHD 770** drives the desktop |
| **RAM** | 16 GiB DDR5 |
| **GPU acceleration** | One **Tesla V100 PCIe 32 GiB** (Volta, `sm_70`) |
| **NVIDIA / CUDA** | Proprietary **580.196.11**, CUDA Toolkit **12.9.86**. The CUDA 13.0 banner in `nvidia-smi` reports driver capability, not the installed toolkit or application support for Volta. |
| **System and home storage** | Four Optane M10 modules in RAID10 for the system; two SSDs in RAID1 for `/home` |
| **Bulk storage** | Two 10 TB disks in a Btrfs mirror. Mirroring does not replace a separate, tested backup. |

Keep the known-good driver and CUDA environment separate from experiments. Local workloads have run on the V100; sustained-load cooling and any new package build still need workload-specific verification.

### Selecting the future compute platform

First identify a model and workload that satisfy Huey's requirements for reasoning, tool use, context length, latency, concurrent Pebble requests and reliability. Then compare compatible GPUs, usable VRAM **including KV-cache overhead**, supported quantization formats, throughput, energy, software longevity, landed cost in **CAD**, PCIe/interconnect topology, cooling and power. Select motherboard/CPU/RAM **after** these needs are understood.

**Aggregate VRAM does not become one coherent memory pool simply by installing several cards.** Model sharding and peer-to-peer transfer require explicit runtime/topology tests. A larger model or an older/cheaper card is not automatically the better engineering choice. No additional V100 purchase is a V223 prerequisite.

[Verified V100 driver baseline](docs/hardware/tesla-v100-nvidia-driver-baseline.md) · [GNOME VRAM panel](docs/integrations/gnome-vram-panel.md) · [Hardware Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Hardware) · [Distributed Computing Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Distributed-Computing)

## Cognition Stack

The **Walnut** is Huey's replaceable local model service, not an unrestricted controller. **V223 prefers one main shared Walnut serving multiple separately bounded Pebble identities and contexts**, with specialist or testing models permitted. Sharing weights must never silently merge private memory, credentials, civic privileges, or tool access. Distinct contexts are an engineering design; **they do not by themselves establish independent consciousness, agency or constitutional citizenship**.

### Operator and development runtime

**PyHuey/PyGPT** are current integration and development foundations; the production **Huey Console** is not yet qualified.

- **Python:** `pyproject.toml` declares `>=3.13,<3.14`; Python 3.13 is the supported release target.
- **Package identity:** the distribution is `hueyos` (last inspected release metadata `0.2.0`), while the import tree is `src/huey`.
- **Ollama:** local model execution on the single V100 has been demonstrated with a reported Qwen-class model; not the distributed production Walnut.
- **RAG:** a local EmbeddingGemma retrieval test used PyGPT (implementation provenance only); PyHuey is the active cockpit name. This is **not** the durable, authorized Rock.
- **ComfyUI:** CUDA FP16 image-generation testing succeeded; integration through resource-aware scheduling remains work.
- **Audio:** Faster-Whisper file transcription and Kokoro speech synthesis have run on the V100. A continuous Legion microphone-to-core-to-speaker workflow is not yet qualified.
- **Video, vision and other model backends:** optional research, not core capabilities already proven.

#### Install upstream PyGPT on an operator workstation

The [upstream PyGPT desktop application](https://pypi.org/project/pygpt-net/2.9.1/)
is pinned in [`requirements-pygpt.txt`](requirements-pygpt.txt). Install it in
its own Python 3.13 virtual environment. HueyOS's headless install does not
require it. Do not combine the two requirements files or apply HueyOS's
`constraints.txt` to the upstream PyGPT environment: version 2.9.1 requires
`packaging>=25.0,<26.0`, while HueyOS pins `packaging==26.4`.

```bash
pygpt_env="$HOME/.local/opt/huey-pygpt-2.9.1"
python3.13 -m venv "$pygpt_env"
"$pygpt_env/bin/python" -m pip install -r requirements-pygpt.txt
"$pygpt_env/bin/python" -m pip check
PYGPT_EXECUTABLE="$pygpt_env/bin/pygpt" huey-pygpt doctor
```

Run `huey-pygpt doctor` from your HueyOS environment. If PyAudio must build
from source, install the PortAudio development headers (on Debian/Ubuntu,
`portaudio19-dev`) and matching Python development headers first.

### Banana Brain

[Banana Brain](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Banana-Brain) is the foundation for shared GPU/CPU resource management: job records, quotas/reservations, telemetry, priorities, watchdogs and adapters. **V223 locates orchestration as a portable HueyOS core service, not a privilege of the i9's GUI.** Existing single-host code does not prove authenticated multi-node allocation, exactly-once side effects, live failover, cross-node state recovery or a qualified shared-Walnut schedule.

### Model research

**`gpt-oss-120b` and other large open-weight models remain candidates, not requirements.** V100 `sm_70` does not provide the modern numerical-format support assumed by some native runtimes. Choose inference backends, numerical formats and target hardware by reproducible model-fit/performance tests. Favor intra-node GPU sharding for communication-sensitive model partitions unless cross-node bandwidth measurements justify another design.

## Pebbles, Districts, and the Atom

V223 retains the **proposed, unratified RC1.3 collective specification**. Constitutional districts and Pebble identities are **logical**; they do not correspond one-to-one with physical nodes, GPUs or model processes.

- **Founding research model:** 64 original citizen configurations → 128 → **256 proposed citizens** through two generations of exact bifurcation; this population is **not deployed**.
- **Districts:** four founding logical districts with **64 proposed citizens each**; a district is not an accelerator assignment.
- **Pebble:** a proposed bounded, persistent civic/context identity with specific permissions, lineage, role and private-memory boundaries.
- **Atom:** historical alias for a four-district grouping.
- **Exact bifurcation:** one active original retires and two distinct descendants carry an authorized ancestral reference, separate new credentials and divergent future memory.
- **Augmented bifurcation:** a parent continues while an authorized new identity inherits selected traits, **not** the parent's private vault by default.

Individual Pebble isolation must be enforced by identity, permissions, durable state, per-context reset and audited tool execution. Scheduling multiple prompts against one shared LLM does **not** independently validate civic identity or cognition.

### The Pulse

RC1.3 research retains the proposal of **four minutes unified plus four minutes diversified** computation. It has not been benchmarked or approved as a live operating guarantee. Model/context switch costs, restoration, latency, fairness and thermal pressure must be measured. Safety protections preempt the Pulse.

[Collective Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Pebbles-and-Districts) · [Memory Architecture](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Memory-Architecture)

## Governance and Constitution

The **Third-Generation RC1.3 Constitution** is the unchanged proposed constitutional design carried into V223: Preamble, ten chapters, unexecuted Closing/Ratification and nine proposed Schedules. Its research series is non-normative. **No ratification has occurred and constitutional offices are not operationally qualified.**

| Institution | Proposed organization |
| --- | --- |
| **Senate** | Eligible active citizens not presently holding executive or judicial office |
| **President** | **One**, directly elected by eligible citizens; four-month term, maximum four consecutive terms followed by a one-term cooloff |
| **Supreme Court** | **Four Justices**, one elected from each founding District; **three lawful concurrences** required for any binding judgment |
| **Founding Father** | Founding bootstrap with limited independently constrained advisory and preservation functions |
| **Human Counterpart** | Retains project authorship/canon and human maintenance authority, separate from proposed internal civic offices |

**Proposed voting thresholds:** For each signed frozen eligible roll `E`, count authenticated Yes (`Y`), No (`N`), Abstain (`A`), valid participation `P=Y+N+A` and substantive votes `S=Y+N`. A District block requires `P >= ceil(4E/5)` and `S >= ceil(2E/3)`. Authenticated abstentions count toward participation but not substantive turnout; they are not presumed incapacity or wrongdoing.

- **Ordinary law:** `Y > N` in each approving valid District, with **three of four** positive blocks required (plus other lawful stages).
- **Special District votes:** `Y >= ceil(2S/3)` across at least three valid District blocks, where applicable.
- **Founding ratification:** `Y >= ceil(2E/3)` in **all four** founding Districts, with independent certification and the applicable turnout rules.

These are **proposed constitutional procedures**, not operational elections or permissions. They supersede the older V220 description of **128 job roles per District, three Justices and routine Founder tie-breaking**. There are **five proposed active special offices**: one President and four Justices.

Neither AI-generated office titles nor HIMS sender names constitute authenticated authority. Physical safety and host privilege checks remain separate.

[Constitution and Governance Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Constitution-and-Governance)

## Memory and HIMS

### Persistent records and the Rock

The documented canonical **HoneycombStorage** implementation uses **JSON files**, not SQLite; a different **HoneycombStore** is in-memory. Banana Brain's job store uses SQLite. Existing local file ingestion, indexing and retrieval are useful prototypes, but are **not** yet an independently available authoritative **Rock**, secure Pebble vault or transactional, authenticated governance record.

The first core prototype may keep its state on the i9. A later claim of operation with the i9 off requires independently hosted, recoverable state, tested restores, clear key custody and successful disconnect/reconnect tests.

### HIMS — Huey Internal Messaging System

The repository has several distinct messaging representations; they must not be described as one finished encrypted network:

1. `huey.messaging`: local append-only JSONL messages and lifecycle events.
2. `huey.hims`: earlier ShadowHIMS/ThunderMail mailbox, validation and ledger components.
3. `huey.core.messaging`: structured transport-independent envelopes.

Future consolidation requires explicit authenticated node identity, sender/recipient authorization, confidential transport where required, replay resistance, schema migration, recoverable queues and audit. **Messaging is not authority to act.** In particular, Interface Node requests cannot substitute for server-side governance and tool-permission checks.

[HIMS Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/HIMS) · [Memory Architecture Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Memory-Architecture)

## Security and Safety

HueyOS must separate **AI proposals**, **authenticated identities**, **capability authorization**, **operating-system privileges**, **civic decisions**, and **independent physical safety**.

The repository includes privileged-operation checks, named API operator/admin credentials, selected task-owner controls, explicit confirmation requirements and structured decision logging. These are meaningful foundations, not a complete verified security system. External identity, third-party plugin capability coverage, tamper-resistant audit records, encrypted collective messaging and private Pebble vaults remain incomplete.

The dated security risk register also requires independent confirmation that an earlier exposed credential was revoked and its usage reviewed. Removing it from live documentation did not revoke it.

Physical emergency controls must not depend on LLM judgment, HIMS delivery or governance timing. V4 requires verified electrical protection, cooling, mechanical safe states and an appropriately engineered emergency stop. The proposed Yellow/Orange/Red escalation model does not replace these controls.

[Security and Safety Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Security-and-Safety) · [Security Risk Register](docs/security/current-risk-register-2026-11-03.md)

## LabTech

The i9 has two roles: initial core host and lab workstation. The Legion Go is dedicated Huey equipment, not a spare lab machine. Briefcase is on hold as a spare terminal. The 2017 iMac 5K is archived because of recurring stability issues and is off both active lists.

## Development Status and Priorities

The [Development Roadmap](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Development-Roadmap) describes earlier work. The first integration milestone is client reconnect and durable state on the existing hardware.

### Dated quality evidence — November 13, 2026

The earlier review recorded `hueyos` 0.2.0, Python 3.13 support, an **80%** combined coverage gate (with a later **90%** goal), and a historical full-suite result from PR #923 of **888 passed, 16 skipped, 59.84% coverage**. At that review, CI had a pytest collection conflict and kernel-builder Ruff diagnostics. **These are dated observations, not a claim that the current main branch is still failing or now passing.** Re-run and record current checks before release acceptance.

### Near-term implementation sequence

1. **Preserve the working i9.** Keep a verified storage map, backups, and driver and kernel rollback paths. The patched 7.4 release-candidate kernel is a lab build, not a stable release.
2. **Prove one Legion-to-core request.** Use the direct wired link, retrieve one known record, then close and reopen the client without losing the core-owned state.
3. **Keep the model replaceable.** Verify that a different backend can answer from the same durable history without granting itself new permissions.
4. **Validate the desk and head separately.** Display hotplug, audio capture, and the four-button reply remote are separate from actuator safety and the optional head computer.
5. **Defer independent infrastructure until needed.** A separately powered host and tested recovery are needed before claiming continuity with the i9 off. RC1.3 and its operational gates remain a distinct research track.

No hardware purchase, installation, or constitutional activation follows from this documentation.

[Testing and Quality Assurance](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki/Testing-and-Quality-Assurance) · [Kernel Upgrade Runbook](docs/runbooks/huey-kernel-upgrade.md) · [GitHub Actions](https://github.com/DylanLRPollock/Monkey-Head-Project/actions)

## Documentation and Canon

| Source | Authority and purpose |
| --- | --- |
| **[Current lab and core direction](docs/architecture/current-lab-and-core.md)** | Dated description of the first i9/Legion setup and its open acceptance tests |
| **[Master Plan V223](master-plan-v223.json)** | Machine-facing **proposed** November baseline. Retained as a versioned artifact, not a live inventory |
| **Historical V222 / V221** | Design lineage and provenance retained inside V223; superseded hardware targets are not current procurement commitments |
| **RC1.3 Constitution and Schedules** | Unchanged **proposed, unratified** internal governance framework |
| **RC1.3 Research and October phase packages** | Non-normative research and audit evidence. Earlier drafts and reference tests do not establish deployment. |
| **README** | Human-facing explanation of the current direction and dated capability evidence |
| **[GitHub Wiki](https://github.com/DylanLRPollock/Monkey-Head-Project/wiki)** | Detailed project documentation, which may lag the dated architecture note |
| **[dlrp.ca](https://www.dlrp.ca)** | Public project narrative; website synchronization is not claimed |

**Only Dylan L.R. Pollock may approve canonical project design changes.** A README update, an LLM response, a branch, a model-generated office, or an unratified constitutional simulation cannot independently enact project policy or civic authority.

Architectural decisions are not deployment evidence. Every hardware, security, integration and governance claim should retain its source, status and review date.

## License and Provenance

Project code is licensed under **GPL-3.0**, with current package metadata declaring **`GPL-3.0-only`**. Check repository license files and each third-party component/model/asset's terms for precise redistribution obligations.

Earlier shells, Raspberry Pi experiments, historical Federation terms, the old permanent i9 Brain placement, and studied multi-V100/EPYC designs remain valuable **documented project history**, not active V223 hardware requirements.

**Breathing new life into old tech** is a discipline of sustainable engineering—not a requirement to keep any particular obsolete part in the critical path.

---

<p align="center"><strong>Breathing new life into old tech.</strong></p>

