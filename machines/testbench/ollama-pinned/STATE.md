# TestBench GPU Setup — Current State

## Architecture

| GPU | Service | Pinning | Port (testbench) | Port (desktop fwd) | Auto-unload? |
|-----|---------|---------|------------------|--------------------|--------------|
| GPU0 | `ollama-qwen35-gpu0` systemd svc | CUDA_VISIBLE_DEVICES (`GPU-22b9dafe…`) | 18672 | 11443 | **Yes** — child llama-server passes `--keep 4`, unloads after ~4s idle |
| GPU1 Model: **not on Ollama** — runs on standalone llama-server :18091 (`device CUDA1`). The pinned service config (`ollama-qwen35-gpu1`) exists but is unused for this model. The keep_alive=−1 was set but doesn't matter since the model isn't loaded through ollama. | N/A (service unused) | Standalone: `--device CUDA1` | 18091 | None needed — loaded externally during setup | **Never** — llama-server is started with no `--keep` flag, persists indefinitely |
| Default Ollama | Unpinned instance | None (first GPU wins) | 11434 | 11442⛔ | N/A |

## Model Routing Summary

| GPU | Tag (current) | Size | Quant | Context | Status | Load Method |
|-----|---------------|------|-------|---------|--------|-------------|
| GPU0 | `qwen3.8-27b-64k:latest` | 19 GB | Q4_K_M | 64K | **Fragile** — idle ~4 s → gone | Pinned ollama instance at 18672 (fwd to desktop 11443) |
| GPU1 | `qwen3.6-35b-single-262k-q4kv-gpu1-interactive` | 21 GB | Q4_K_M | 192K | **Stable** — persists forever | Standalone llama-server at 18091 (`--device CUDA1`) |

GPU VRAM: GPU0 ≈ 22/24 GiB · GPU1 ≈ 23/24 GiB (both ~full)

Default Ollama (11434/11442) is offline; stray loads there would land on whichever card first and could collide with pinned services.

## What Works

- ✅ Waybar toggle (`Mod+Y`) — correctly reads both GPUs
- ✅ GPU1 model **never unloads** — standalone llama-server has no `--keep` flag
- ✅ Both pins have `OLLAMA_KEEP_ALIVE=-1` (won't kill child servers early)
- ✅ Desktop SSH forwards (11442, 11443, 11444) — stable via systemd user service

## What Doesn't Work / Is Fragile

- ❌ GPU0 models **expire after ~4 s idle** despite `keep_alive=-1`. Child llama-server spawned by Ollama always passes `--keep 4`, its own idle timer independent of the parent's policy. The env var stops the orchestrator from sending SIGKILL but doesn't control what the child does with `--keep`.
- ⚠️ Default Ollama (11434/11442) is offline — any load there would be a coin-flip on which GPU gets it and could collide with pinned services. Leave until/unless you need it for some workload.

## Why GPUs Behave Differently

| | GPU0 | GPU1 |
|-|------|------|
| **Server** | Ollama orchestrator (`ollama serve`) | Standalone `llama-server` |
| **Idle timeout** | `--keep 4` on child → ~4 s idle | No `--keep` flag → never unloads |
| **Persistence** | Needs a fresh ping every few minutes | Loads once, stays forever |

Setting the model tag to `q4kv-gpu0` doesn't help because the problem is the **server**, not the weight files. Ollama's orchestrator adds `--keep 4` to its child process regardless of which model it serves.

## Notes for Future Cleanup / Decision Point

To fix, you would:
1. **Move GPU0 load to standalone llama-server** (like GPU1): create a second instance at another port (e.g. :18092) configured with `--device CUDA0`. Consistent behavior, same pattern as GPU1.
2. **Or stop using ollama on testbench entirely**, use only llama-server per-GPU. Cleaner but more manual setup.

Model tags on testbench are shallow Modelfile overlays (reference parent blobs in `~/.ollama/models/blobs/sha256-*`); weights themselves are shared.

## Last Updated

2026-11-20 — pinned services both set to `keep_alive=-1`; GPU0 model loaded; GPU1 confirmed persistent.
