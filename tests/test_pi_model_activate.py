"""Offline characterization tests; never contact endpoints or manipulate GPUs.

These pin current behavior, including limitations, rather than certify safe
multi-session inference. All external I/O is denied unless explicitly mocked.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "machines/testbench/pi-model-router/activate.py"
spec = importlib.util.spec_from_file_location("pi_activate_under_test", SOURCE)
activate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(activate)


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.temp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for name, value in {
            "STATE_DIR": self.temp / "state",
            "STATE_FILE": self.temp / "state/active.json",
            "LOCK_FILE": self.temp / "activate.lock",
        }.items():
            self.stack.enter_context(patch.object(activate, name, value))
        for name in ("urlopen", "os.kill", "subprocess.run", "subprocess.check_output"):
            self.stack.enter_context(patch.object(
                activate if "." not in name else getattr(activate, name.split(".")[0]),
                name.split(".")[-1], side_effect=AssertionError(f"unexpected external I/O: {name}"),
            ))

    def test_unknown_profile_does_not_clear(self):
        with patch.object(activate, "clear_known_models") as clear:
            with self.assertRaisesRegex(RuntimeError, "unsupported profile"):
                activate.activate("not-a-profile")
            clear.assert_not_called()

    def test_ready_profile_is_noop(self):
        with patch.object(activate, "profile_is_ready", return_value=True), patch.object(activate, "clear_known_models") as clear:
            self.assertFalse(activate.activate("qwen35-gpu0-64k")["changed"])
            clear.assert_not_called()
            self.assertFalse(activate.STATE_FILE.exists())

    def test_missing_endpoint_fails_without_publishing_state(self):
        with patch.object(activate, "profile_is_ready", return_value=False), patch.object(activate, "systemctl"), patch.object(activate, "router_active", return_value=False), patch.object(activate, "ollama_models", side_effect=RuntimeError("endpoint unavailable")):
            with self.assertRaisesRegex(RuntimeError, "endpoint unavailable"):
                activate.activate("qwen35-gpu0-64k")
            self.assertFalse(activate.STATE_FILE.exists())

    def test_missing_tag_is_detected_after_clear_current_limitation(self):
        calls = []
        with patch.object(activate, "profile_is_ready", return_value=False), patch.object(activate, "clear_known_models", side_effect=lambda: calls.append("clear")), patch.object(activate, "request_json", side_effect=lambda *a, **k: calls.append("tags") or {"models": []}):
            with self.assertRaisesRegex(RuntimeError, "not listed"):
                activate.activate("qwen35-gpu0-64k")
        self.assertEqual(calls, ["clear", "tags"])
        self.assertFalse(activate.STATE_FILE.exists())

    def test_success_publishes_prepared_profile_not_inference(self):
        model = activate.PROFILES["qwen35-gpu0-64k"]["model"]
        with patch.object(activate, "profile_is_ready", return_value=False), patch.object(activate, "clear_known_models"), patch.object(activate, "request_json", return_value={"models": [{"name": model}]}) as request:
            result = activate.activate("qwen35-gpu0-64k")
        self.assertTrue(result["ready"])
        self.assertEqual(json.loads(activate.STATE_FILE.read_text())["profile"], "qwen35-gpu0-64k")
        self.assertEqual(request.call_args.args, ("http://127.0.0.1:18672/api/tags",))
        self.assertFalse(activate.STATE_FILE.with_suffix(".tmp").exists())

    def test_gpu_occupancy_blocks_readiness(self):
        with patch.object(activate, "gpu_memory_used", return_value=[513, 0]), patch.object(activate, "check_known_gpu_processes"):
            with self.assertRaisesRegex(RuntimeError, "not clear"):
                activate.check_idle_gpu_memory()

    def test_failure_reports_json_and_nonzero(self):
        output = io.StringIO()
        with patch.object(activate.sys, "argv", ["activate.py", "qwen35-gpu0-64k"]), patch.object(activate, "activate", side_effect=RuntimeError("preparation failed")), contextlib.redirect_stdout(output):
            self.assertEqual(activate.main(), 1)
        self.assertEqual(json.loads(output.getvalue()), {"error": "preparation failed"})

    def test_two_helper_calls_serialize_but_do_not_lease_inference(self):
        first_inside = threading.Event()
        second_at_lock = threading.Event()
        release_first = threading.Event()
        entered = []
        results = []
        real_flock = activate.fcntl.flock

        def flock(fd, operation):
            if threading.current_thread().name == "second":
                second_at_lock.set()
            return real_flock(fd, operation)

        def prepare(_name):
            entered.append(threading.current_thread().name)
            if len(entered) == 1:
                first_inside.set()
                if not release_first.wait(5):
                    raise RuntimeError("test synchronization timeout")
            return {"ready": True}

        def run():
            results.append(activate.main())

        with patch.object(activate.sys, "argv", ["activate.py", "qwen35-gpu0-64k"]), patch.object(activate.fcntl, "flock", side_effect=flock), patch.object(activate, "activate", side_effect=prepare), contextlib.redirect_stdout(io.StringIO()):
            first = threading.Thread(target=run, name="first")
            second = threading.Thread(target=run, name="second")
            first.start()
            try:
                self.assertTrue(first_inside.wait(5))
                second.start()
                self.assertTrue(second_at_lock.wait(5))
                self.assertEqual(entered, ["first"])
            finally:
                release_first.set()
                first.join(5)
                if second.ident is not None:
                    second.join(5)
            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
        self.assertEqual(entered, ["first", "second"])
        self.assertEqual(results, [0, 0])
        # main() returns and releases its lock; there is no request-lifetime
        # inference lease. This test does not certify concurrent GPU safety.


if __name__ == "__main__":
    unittest.main()
