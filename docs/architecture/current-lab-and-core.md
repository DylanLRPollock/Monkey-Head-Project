# Current lab and core direction

**2026-12-17 · Design and lab status, not a deployment claim**

HueyOS core is a role, not a particular PC or model. It is the service boundary that owns durable state, runs models through replaceable backends, and decides which tool actions are allowed. The i9 is the first host for that role. The Legion Go is the operator station; it does not need to carry the model or become the only copy of the project's history.

## Hardware and workflow

| Element | Assignment | Status |
| --- | --- | --- |
| i9 with PCIe V100 | Initial core host and lab workstation; Debian stable | Local inference, embedding retrieval, file transcription, and Kokoro voice have been exercised separately. This is not proof of a unified core service. |
| Lenovo Legion Go | Dedicated portrait control station on Debian Forky, running the [native Huey Console prototype](https://github.com/DylanLRPollock/Monkey-Head-Project/blob/main/tools/huey-console/README.md) | Built-in mic capture, CPU transcription and editable text were verified on the Legion. Core connectivity is not implemented in this prototype. |
| BOYA Magic and external display | Optional station peripherals | Not needed for the verified built-in mic workflow. External-display behavior is deferred. |
| YK04 receiver and Arduino Uno | USB reply remote at the Legion, not a motor-control path | Receiver marking identified. Verify the matching transmitter, receiver pinout, voltage, and button behavior before wiring. |
| Head and optional Raspberry Pi | Local sensors, audio, and physical controls as needed | Pi is not required for the first reply remote. Motion safety must remain independent of the model and network. |
| Briefcase; 2017 iMac 5K | Briefcase is on hold as a spare terminal; iMac is archived after recurring instability | Neither is required for the active path. |
| Farm | Possible later independent compute host | Deferred; no purchases or activation implied. |

## Desk integration

- Keep the Legion's built-in screen in portrait for the native recorder and transcript editor. External displays and monitor hotplug automation are out of scope for this prototype.
- Use the Legion dock's Ethernet and the i9's unused onboard Ethernet for a private direct connection. Give the two endpoints distinct IP addresses on the same wired subnet, separate from the Wi-Fi subnet. Do not configure a default gateway on the wired link; keep Wi-Fi as the internet route. A switch or second wired card is optional. Network placement does not replace service authentication.
- Use the four-button remote for explicitly pending low-risk replies, such as Yes or No. Ignore presses without a pending question; do not reuse the same buttons as an emergency stop or as blanket approval for consequential actions.
- Keep the desktop client and core environments separate. A client request does not grant local file or shell access on the i9. Start with scoped read-only diagnostics rather than remote shell execution.

## What remains to prove

1. From the Legion, ask for a known record and verify which core-owned source supplied the answer.
2. Close and reopen the desktop client. Verify that the i9 retained the relevant state and that the client can resume without re-entering it.
3. Switch the model backend. Verify that context and permissions still come from the same records, rather than from a particular model or UI.
4. Check portrait, sleep/wake, mic capture, monitor hotplug, and reply events separately. Distinguish a disconnected client from an unavailable core. Do not claim the i9 can shut down while the services it hosts keep running.

## How the historical documents fit

The October work separated the Walnut (model service), Rock (durable records), and operator interface. The current desk and i9 roles use that separation without depending on a working Farm or constitutional runtime.

For historical review, Phase 1 records the baseline audit, Phase 2 **v2.1** is the schedule edition used by the reconciled Phase 3 Constitution, Phase 4 explains the design, and Phase 5 records reference tests and open issues. The standalone early chapters and original decision register are source evidence, not substitutes for the reconciled drafts. Phase 5 did not qualify a live system. Check its findings against the exact later release before labeling any of them still open; in particular, the repository's research TOC already lists the historical appendix. The original archives and proposed constitutional text are not modified by this architecture update.
