# TestBench GPU Setup — Historical Observations and Open Diagnosis

## Evidence status

The setup observations below were recorded on 2026-11-20, not rechecked live.
Documentation correction 2026-12-05: the earlier explanation that child
`llama-server --keep 4` means a four-second idle timeout is **unverified**.
In standard llama.cpp CLI semantics, `--keep` controls prompt tokens retained
when shifting context, not model idle lifetime. The exact deployed runner's
version/help and logs must be checked before attributing an unload to that flag.
Absence of `--keep` also does not guarantee indefinite residency.

No services, models, or runtime configuration were changed for this correction.

## Recorded architecture (2026-11-20)

| Route | Service / endpoint | Desktop forward | Reported behavior, not current verification |
|-------|--------------------|-----------------|---------------------------------------------|
| GPU0 | `ollama-qwen35-gpu0`, CUDA_VISIBLE_DEVICES (`GPU-22b9dafe…`), :18672 | :11443 | Model reportedly disappeared after about four idle seconds; cause unconfirmed |
| GPU1 | Standalone llama-server :18091, `--device CUDA1`; pinned `ollama-qwen35-gpu1` config existed but was unused for this model | None recorded as needed | Model reportedly remained resident during observation; not a guarantee |
| Default Ollama | Unpinned :11434 | :11442 | Reported offline; do not load blindly into shared GPUs |

| GPU | Recorded model | Size / quantization | Recorded context |
|-----|----------------|---------------------|------------------|
| GPU0 | `qwen3.8-27b-64k:latest` | 19 GB / Q4_K_M | 64K |
| GPU1 | `qwen3.6-35b-single-262k-q4kv-gpu1-interactive` | 21 GB / Q4_K_M | 192K in the old note; model label and actual configured context require reconciliation |

Recorded VRAM use was approximately 22/24 GiB on GPU0 and 23/24 GiB on GPU1.
The note reported Waybar `Mod+Y` reading both GPUs and systemd-managed Desktop
SSH forwards. Both pinned Ollama services were configured with
`OLLAMA_KEEP_ALIVE=-1`; configuration is not proof that every request or runner
honors the intended residency policy.

## Diagnosis required before migration

Keep separate: a model disappearing from `/api/ps`, a child process exiting,
GPU memory being released, and a service restarting. They are not equivalent.

In an owner-approved quiet window:
1. Record the exact Ollama/runner versions, executable paths and `--help` output.
2. Capture effective service configuration and process arguments without secrets.
3. Correlate timestamped `/api/ps`, process lifetime, GPU memory and service logs.
4. Check request-level `keep_alive` and any wrapper/client unload requests.
5. Establish reproducible behavior before changing servers or residency policy.

This document does not authorize inference, unloading, or interrupting other
workloads. Existing evidence should be inspected before a new reproduction.

## Possible later options (not approved fixes)

Standalone per-GPU llama-server is an option if the measured requirements favor
it, not a proven cure for the reported behavior. The current activation helper
uses Ollama `/api/ps`, `/api/tags`, and `/api/generate` endpoints: replacing an
Ollama service at the same port with a `/v1` server would not preserve that
management contract. Any migration needs explicit profile/readiness/unload
support, GPU ownership checks, isolated tests and a rollback plan.

Model tags were documented as shallow Modelfile overlays sharing parent blobs
under `~/.ollama/models/blobs/sha256-*`; do not duplicate or remove weights as
part of a diagnostic experiment.
