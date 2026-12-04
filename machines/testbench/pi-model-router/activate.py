#!/usr/bin/env python3
"""Prepare TestBench for one Pi local-model route, releasing known GPU conflicts.

This does not send inference. Pi's selected physical route performs the actual
request after this command returns. Only the six explicitly named profiles
are supported; unknown routes fail closed.
"""

from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

OLLAMA_PORTS = (11434, 18672, 18673)
ROUTER_PORT = 18091
ROUTER_UNIT = "testbench-llamacpp-router.service"
IDLE_GPU_LIMIT_MIB = 512
STATE_DIR = Path.home() / ".local/state/pi-model-activate"
STATE_FILE = STATE_DIR / "active.json"
LOCK_FILE = Path("/tmp/pi-model-activate.lock")

PROFILES = {
    "qwen35-gpu0-64k": {"kind": "ollama", "port": 18672, "model": "qwen3.6-35b-interactive-ctx64k-gpu0:latest"},
    "qwen35-gpu1-64k": {"kind": "ollama", "port": 18673, "model": "qwen3.6-35b-interactive-ctx64k-gpu1:latest"},
    "qwen35-dual-512k": {"kind": "router", "model": "qwen3.6-35b-dual-512k"},
    "qwen38-dual-512k": {"kind": "router", "model": "qwen3.8-27b-dual-512k"},
    "qwen38-gpu0-64k": {"kind": "ollama", "port": 18672, "model": "qwen3.8-27b-64k:latest"},
    "qwen38-gpu1-64k": {"kind": "ollama", "port": 18673, "model": "qwen3.8-27b-64k:latest"},
}


def request_json(url: str, payload: dict | None = None, timeout: float = 8) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as response:
            return json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"HTTP check failed for {url}: {exc}") from exc


def systemctl(action: str) -> None:
    result = subprocess.run(
        ["systemctl", "--user", action, ROUTER_UNIT],
        text=True,
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError(f"systemctl {action} {ROUTER_UNIT} failed: {result.stderr.strip()}")


def router_active() -> bool:
    result = subprocess.run(
        ["systemctl", "--user", "is-active", ROUTER_UNIT],
        text=True,
        capture_output=True,
        timeout=8,
    )
    return result.stdout.strip() == "active"


def router_models() -> list[dict]:
    data = request_json(f"http://127.0.0.1:{ROUTER_PORT}/models")
    return data.get("data", [])


def ollama_models(port: int) -> list[dict]:
    data = request_json(f"http://127.0.0.1:{port}/api/ps")
    return data.get("models", [])


def router_worker_healthy(model: dict) -> bool:
    args = model.get("status", {}).get("args", [])
    try:
        port = int(args[args.index("--port") + 1])
        request_json(f"http://127.0.0.1:{port}/health", timeout=3)
        return True
    except (RuntimeError, ValueError, IndexError):
        return False


def unload_ollama(port: int, model: str) -> None:
    data = request_json(
        f"http://127.0.0.1:{port}/api/generate",
        {"model": model, "prompt": "", "keep_alive": 0, "stream": False},
        timeout=45,
    )
    if data.get("error"):
        raise RuntimeError(f"Ollama unload failed at {port} for {model}: {data['error']}")


def unload_router_models() -> None:
    if not router_active():
        return
    for model in router_models():
        status = model.get("status", {}).get("value")
        if status in {"loaded", "sleeping", "loading"}:
            try:
                result = request_json(
                    f"http://127.0.0.1:{ROUTER_PORT}/models/unload",
                    {"model": model["id"]},
                    timeout=90,
                )
                if result.get("success") is True:
                    continue
            except (RuntimeError, TimeoutError):
                pass
            # Fallback: kill the child worker process (pid 1 parent, pid 2 child)
            args = model.get("status", {}).get("args", [])
            try:
                port_idx = args.index("--port") + 1
                port = int(args[port_idx])
            except (IndexError, ValueError):
                continue
            result = subprocess.run(
                ["ss", "-tlnp"],
                capture_output=True, text=True, timeout=5,
            )
            for line in result.stdout.splitlines():
                if f":{port}" in line and "users:((" in line:
                    pid_match = line.split("pid=")[-1].split(",")[0].strip('"')
                    if pid_match:
                        try:
                            os.kill(int(pid_match), signal.SIGKILL)
                        except (ProcessLookupError, OSError):
                            pass


def clear_known_models() -> None:
    # Stop the router as well as unloading its profiles so no router child can
    # retain GPU memory while an Ollama-pinned profile is selected.
    if router_active():
        unload_router_models()
    systemctl("stop")
    for port in OLLAMA_PORTS:
        for model in ollama_models(port):
            unload_ollama(port, model["name"])

    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        remaining = {port: [m["name"] for m in ollama_models(port)] for port in OLLAMA_PORTS}
        if not any(remaining.values()):
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"Ollama models did not unload: {remaining}")

    if router_active():
        raise RuntimeError("llama.cpp router did not stop")
    check_idle_gpu_memory()


def gpu_memory_used() -> list[int]:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        text=True,
        capture_output=True,
        timeout=8,
    )
    if result.returncode:
        raise RuntimeError(f"nvidia-smi failed: {result.stderr.strip()}")
    used = [int(line.strip()) for line in result.stdout.splitlines() if line.strip()]
    if len(used) != 2:
        raise RuntimeError(f"expected two GPUs, observed memory readings: {used}")
    return used


def check_known_gpu_processes() -> None:
    result = subprocess.run(
        ["nvidia-smi", "--query-compute-apps=process_name", "--format=csv,noheader"],
        text=True,
        capture_output=True,
        timeout=8,
    )
    if result.returncode:
        raise RuntimeError(f"nvidia-smi process check failed: {result.stderr.strip()}")
    allowed = ("lightdm-gtk-greeter", "/ollama/lib/ollama/llama-server", "/src/llama.cpp/build/bin/llama-server")
    unknown = [name.strip() for name in result.stdout.splitlines() if name.strip() and not any(item in name for item in allowed)]
    if unknown:
        raise RuntimeError(f"unknown GPU process(es) are using the cards: {unknown}")


def check_idle_gpu_memory() -> list[int]:
    used = gpu_memory_used()
    check_known_gpu_processes()
    if any(value > IDLE_GPU_LIMIT_MIB for value in used):
        raise RuntimeError(f"GPU memory is not clear (MiB per GPU: {used}); refusing to activate a profile")
    return used


def profile_is_ready(name: str, profile: dict) -> bool:
    try:
        if not STATE_FILE.exists() or json.loads(STATE_FILE.read_text()).get("profile") != name:
            return False
        loaded_ollama = {port: [m["name"] for m in ollama_models(port)] for port in OLLAMA_PORTS}
        if profile["kind"] == "ollama":
            if router_active():
                return False
            expected = profile["model"]
            for port, models in loaded_ollama.items():
                if port == profile["port"]:
                    if any(model != expected for model in models):
                        return False
                elif models:
                    return False
            if not loaded_ollama[profile["port"]]:
                check_idle_gpu_memory()
            else:
                check_known_gpu_processes()
                used = gpu_memory_used()
                other_gpu = 1 if profile["port"] == 18672 else 0
                if used[other_gpu] > IDLE_GPU_LIMIT_MIB:
                    return False
            return True

        if not router_active() or any(loaded_ollama.values()):
            return False
        models = router_models()
        known = {m["id"] for m in models}
        loaded_models = [m for m in models if m.get("status", {}).get("value") == "loaded"]
        loaded = {m["id"] for m in loaded_models}
        if profile["model"] not in known or loaded - {profile["model"]}:
            return False
        if not loaded:
            check_idle_gpu_memory()
        else:
            target = next((m for m in loaded_models if m["id"] == profile["model"]), None)
            if target is None or not router_worker_healthy(target):
                return False
            check_known_gpu_processes()
        return True
    except (RuntimeError, OSError, ValueError, KeyError):
        return False


def activate(name: str) -> dict:
    if name not in PROFILES:
        raise RuntimeError(f"unsupported profile {name!r}; supported: {', '.join(PROFILES)}")
    profile = PROFILES[name]
    if profile_is_ready(name, profile):
        return {"profile": name, "ready": True, "changed": False}

    clear_known_models()
    if profile["kind"] == "ollama":
        tags = request_json(f"http://127.0.0.1:{profile['port']}/api/tags")
        available = {model["name"] for model in tags.get("models", [])}
        if profile["model"] not in available:
            raise RuntimeError(f"expected Ollama model {profile['model']} is not listed on port {profile['port']}")
    else:
        systemctl("start")
        deadline = time.monotonic() + 30
        while True:
            try:
                ids = {model["id"] for model in router_models()}
                if profile["model"] in ids:
                    break
            except RuntimeError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError(f"llama.cpp router did not advertise {profile['model']}")
            time.sleep(1)

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    temp = STATE_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps({"profile": name, "prepared_at": time.time()}, sort_keys=True) + "\n")
    os.replace(temp, STATE_FILE)
    return {"profile": name, "ready": True, "changed": True}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in {"status", "clear", *PROFILES}:
        print(json.dumps({"error": "usage", "commands": ["status", "clear", *PROFILES]}))
        return 2
    command = sys.argv[1]
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if command == "status":
                data = {
                    "router_active": router_active(),
                    "router_loaded": [m["id"] for m in router_models() if m.get("status", {}).get("value") == "loaded"] if router_active() else [],
                    "ollama_loaded": {str(port): [m["name"] for m in ollama_models(port)] for port in OLLAMA_PORTS},
                    "gpu_memory_used_mib": subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                        text=True,
                        timeout=8,
                    ).splitlines(),
                    "prepared_profile": json.loads(STATE_FILE.read_text()).get("profile") if STATE_FILE.exists() else None,
                }
            elif command == "clear":
                clear_known_models()
                STATE_FILE.unlink(missing_ok=True)
                data = {"cleared": True, "gpu_memory_used_mib": check_idle_gpu_memory()}
            else:
                data = activate(command)
            print(json.dumps(data, sort_keys=True))
            return 0
        except Exception as exc:  # report a bounded machine-readable failure to Pi
            print(json.dumps({"error": str(exc)}, sort_keys=True))
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
