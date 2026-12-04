# TestBench Pi model-switch pilot

This is a Desktop-only, temporary Pi extension for testing exclusive local-model
switching on TestBench. It does not modify Pi's persistent `models.json` or
`settings.json`; run it with `try-testbench-picker.sh` to get a scoped list of
five hosted choices plus six local routes.

The extension registers six virtual local models. Before a local request, it
calls `testbench` over SSH. The TestBench helper unloads known Ollama and
llama.cpp profiles, checks that both GPUs are clear, and prepares the selected
backend. Pi then sends the actual user request to the selected physical route.
Switching profiles therefore evicts the previous local model; the new profile
loads when the request arrives. Selecting a hosted model after a local route
also requests cleanup.

## Try it

From the Desktop:

```bash
~/.dotfiles/machines/desktop/pi-model-router/try-testbench-picker.sh
```

Use `/model` in the initial scoped list and stay in scoped mode for the pilot.
The list currently has the four configured OpenAI Codex choices, Gemini, three
Qwen3.6 35B routes, three Qwen3.8 27B routes (GPU0, GPU1, and dual-GPU 512K).
Selecting a local route clears/prepares GPU resources; the first prompt then
loads the profile and can take longer than a hosted request.

To quit without saving a session, use the normal Pi quit key/command. The
launcher passes `--no-session`; this does not change persistent settings.

## Pilot safety and known limits

- This is a single-user pilot. Do not run another TestBench inference session
  or change local routes while a request is in flight; the manager serializes
  profile switches, but does not hold a cross-request GPU lease.
- The manager only recognizes its six named profiles and three Ollama ports.
  Unknown GPU processes, more than 512 MiB after cleanup, unreachable endpoints,
  or missing model IDs cause it to fail closed rather than load a profile.
- The 35B dual route loaded and answered a short Pi request using a router preset
  with `--ctx-size 524288`; the server's model metadata still reports 262144.
  Full 512K-context use has not been tested.
- The 27B dual-GPU 512K preset now uses q8_0 K/V cache. It loaded successfully
  and its worker health check passed with runtime `n_ctx=524288`; model metadata
  still reports a 262144 training context. No inference or long-context test has
  validated 512K use yet.
- The visual `/model` selection flow has not been accepted by an operator yet.
  The CLI route tests prove dispatch and activation, not that the user-facing
  selector renders exactly as intended.
- This pilot covers Desktop → TestBench only; it is not a multi-machine rollout.

The TestBench activation helper source is
[`../../testbench/pi-model-router/activate.py`](../../testbench/pi-model-router/activate.py).
