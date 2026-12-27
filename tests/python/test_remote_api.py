"""Remote hot Runtime client/server tests (remotefunc protocol; no AutoIt input)."""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from autoit_flow.errors import AfError
from autoit_flow.remote import RemoteRuntime, connect
from autoit_flow.runtime import Runtime

_HAS_REMOTEFUNC = importlib.util.find_spec("remotefunc") is not None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _FakeRPCHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        server = self.server
        server.requests.append(payload)  # type: ignore[attr-defined]
        responder = server.responder  # type: ignore[attr-defined]
        if responder is None:
            response = {"success": True, "result": {"ok": True, "result": {"received": payload}}}
        else:
            response = responder(payload)
        body = json.dumps(response).encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


class FakeRPCTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeRPCHandler)
        self.server.requests = []  # type: ignore[attr-defined]
        self.server.responder = None  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = int(self.server.server_address[1])
        self.client = connect(host="127.0.0.1", port=self.port, timeout=5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _last(self) -> dict:
        return self.server.requests[-1]  # type: ignore[attr-defined]

    def test_namespace_and_runtime_calls_use_remotefunc_protocol(self):
        self.client.screen.shot(rect={"x": 1, "y": 2, "width": 3, "height": 4})
        request = self._last()
        self.assertEqual(request["function"], "autoit_flow.remote_service.rpc_invoke")
        self.assertEqual(request["args"], ["screen", "shot", [],
                                           {"rect": {"x": 1, "y": 2, "width": 3, "height": 4}}])
        self.assertEqual(request["kwargs"], {})

        self.client.layout.find("保存", type="button", scene={"elements": []})
        request = self._last()
        self.assertEqual(request["args"], ["layout", "find", ["保存"],
                                           {"type": "button", "scene": {"elements": []}}])

        self.client.observe(window={"title": "*Notepad*"}, with_layout=True)
        request = self._last()
        self.assertEqual(request["args"], ["__runtime__", "observe", [],
                                           {"window": {"title": "*Notepad*"}, "with_layout": True}])

        self.client.call("screen.shot", {"rect": {"x": 0, "y": 0, "width": 5, "height": 6}}, timeoutMs=250)
        request = self._last()
        self.assertEqual(request["args"], ["__runtime__", "call",
                                           ["screen.shot", {"rect": {"x": 0, "y": 0, "width": 5, "height": 6}}],
                                           {"timeoutMs": 250}])

        self.client.ping()
        self.assertEqual(self._last()["args"][:2], ["__runtime__", "ping"])
        self.client.last_trace_id  # property
        self.assertEqual(self._last()["args"][:2], ["__runtime__", "last_trace_id"])
        self.client.health()
        self.assertEqual(self._last()["args"][:2], ["__remote__", "health"])
        self.client.shutdown()
        self.assertEqual(self._last()["args"][:2], ["__remote__", "shutdown"])

    def test_remote_error_envelope_becomes_af_error(self):
        def responder(payload):
            return {"success": True, "result": {"ok": False, "error": {
                "code": "TARGET_NOT_FOUND", "message": "not here", "hint": "look elsewhere",
                "details": {"namespace": payload["args"][0]},
            }}}

        self.server.responder = responder  # type: ignore[attr-defined]
        with self.assertRaises(AfError) as caught:
            self.client.ocr.find("保存")
        error = caught.exception
        self.assertEqual(error.code, "TARGET_NOT_FOUND")
        self.assertEqual(error.message, "not here")
        self.assertEqual(error.hint, "look elsewhere")
        self.assertEqual(error.details, {"namespace": "ocr"})

        self.server.responder = lambda payload: {"success": True, "result": {"ok": False, "error": {
            "code": "REMOTE_UNSUPPORTED", "message": "live objects stay local"}}}  # type: ignore[attr-defined]
        with self.assertRaises(AfError) as caught:
            self.client.watch.iter("ocr")
        self.assertEqual(caught.exception.code, "REMOTE_UNSUPPORTED")

    def test_non_json_arguments_fail_locally_without_a_request(self):
        before = len(self.server.requests)  # type: ignore[attr-defined]
        with self.assertRaises(AfError) as caught:
            self.client.template.register_matcher("x", lambda ctx: {})
        self.assertEqual(caught.exception.code, "USAGE_ERROR")
        self.assertIn("JSON", caught.exception.message)
        self.assertEqual(len(self.server.requests), before)  # type: ignore[attr-defined]

    def test_missing_daemon_is_remote_unavailable(self):
        port = _free_port()
        client = connect(host="127.0.0.1", port=port, timeout=6)
        with self.assertRaises(AfError) as caught:
            client.ping()
        self.assertEqual(caught.exception.code, "REMOTE_UNAVAILABLE")
        self.assertIn("remote_daemon", caught.exception.hint or "")

    def test_timeout_is_reported(self):
        def slow(payload):
            time.sleep(1.0)
            return {"success": True, "result": {"ok": True, "result": None}}

        self.server.responder = slow  # type: ignore[attr-defined]
        client = connect(host="127.0.0.1", port=self.port, timeout=0.25)
        with self.assertRaises(AfError) as caught:
            client.ping()
        self.assertEqual(caught.exception.code, "TIMEOUT")

    def test_connect_environment_and_validation(self):
        with mock.patch.dict(os.environ, {"AF_REMOTE_HOST": "10.0.0.5", "AF_REMOTE_PORT": "6001",
                                          "AF_REMOTE_TIMEOUT": "7.5"}):
            client = connect()
        self.assertEqual((client.host, client.port, client.timeout), ("10.0.0.5", 6001, 7.5))
        with self.assertRaises(AfError):
            RemoteRuntime(port=0)
        with self.assertRaises(AfError):
            RemoteRuntime(timeout=0)
        with self.assertRaises(AfError):
            RemoteRuntime(port="not-a-port")

    def test_context_manager_detaches_without_shutdown(self):
        before = len(self.server.requests)  # type: ignore[attr-defined]
        with connect(host="127.0.0.1", port=self.port, timeout=5) as client:
            client.ping()
        self.assertEqual(len(self.server.requests), before + 1)  # type: ignore[attr-defined]
        self.assertEqual(self._last()["args"][:2], ["__runtime__", "ping"])


@unittest.skipUnless(_HAS_REMOTEFUNC, "remotefunc is not installed")
class RemoteServiceTests(unittest.TestCase):
    def setUp(self):
        from autoit_flow import remote_service

        self.remote_service = remote_service
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.runtime = Runtime(data_dir=self.root / "data")
        self._previous = (remote_service._STATE.runtime, remote_service._STATE.port)
        remote_service._STATE.runtime = self.runtime
        remote_service._STATE.port = 5555
        remote_service._STATE.stop_event.clear()

    def tearDown(self):
        self.remote_service._STATE.runtime = self._previous[0]
        self.remote_service._STATE.port = self._previous[1]
        self.remote_service._STATE.stop_event.clear()
        self.runtime.close()
        self._tmp.cleanup()

    def test_remote_name_matches_client_constant(self):
        from autoit_flow import remote

        self.assertTrue(_HAS_REMOTEFUNC)
        self.assertEqual(self.remote_service.rpc_invoke.__remote_name__, remote._RPC_FUNCTION)

    def test_server_envelopes_health_runtime_and_af_errors(self):
        invoke = self.remote_service.rpc_invoke.__wrapped__
        health = invoke("__remote__", "health", [], {})
        self.assertTrue(health["ok"])
        self.assertEqual(health["result"]["status"], "ok")
        self.assertEqual(health["result"]["dataDir"], str(self.runtime.data_dir))

        ping = invoke("__runtime__", "ping", [], {})
        self.assertTrue(ping["ok"])
        self.assertTrue(ping["result"]["pong"])

        names = invoke("__runtime__", "action_names", [], {})
        self.assertIn("layout.analyze", names["result"])

        config = invoke("config", "get", [], {})
        self.assertIn("defaultTimeoutMs", config["result"])

        click = invoke("__runtime__", "call", ["input.click", {}], {})
        self.assertFalse(click["ok"])
        self.assertEqual(click["error"]["code"], "USAGE_ERROR")

        trace_id = invoke("__runtime__", "last_trace_id", [], {})
        self.assertTrue(trace_id["ok"])
        self.assertTrue(trace_id["result"] is None or isinstance(trace_id["result"], str))

        unknown = invoke("__remote__", "nope", [], {})
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["error"]["code"], "USAGE_ERROR")

    def test_live_objects_are_rejected_with_remote_unsupported(self):
        result = self.remote_service.rpc_invoke.__wrapped__("watch", "iter", ["ocr"], {})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "REMOTE_UNSUPPORTED")
        self.assertIn("local", result["error"]["hint"])


@unittest.skipUnless(_HAS_REMOTEFUNC, "remotefunc is not installed")
class HotRuntimeDaemonTests(unittest.TestCase):
    def test_daemon_serves_multiple_clients_and_shuts_down(self):
        port = _free_port()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp_path = Path(tmp)
            log_path = tmp_path / "daemon.log"
            with log_path.open("wb") as log:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "autoit_flow.remote_daemon", "--port", str(port),
                     "--data-dir", str(tmp_path / "data")],
                    stdout=log, stderr=subprocess.STDOUT, env=os.environ.copy(),
                )
                try:
                    deadline = time.monotonic() + 60
                    health = None
                    while time.monotonic() < deadline:
                        if proc.poll() is not None:
                            self.fail("daemon exited early: " + log_path.read_text(encoding="utf-8", errors="replace"))
                        try:
                            health = connect(port=port, timeout=5).health()
                            break
                        except AfError as exc:
                            if exc.code not in ("REMOTE_UNAVAILABLE", "REMOTE_ERROR"):
                                raise
                            time.sleep(0.3)
                    self.assertIsNotNone(health, "daemon did not become ready")
                    self.assertEqual(health["status"], "ok")
                    self.assertEqual(health["port"], port)
                    self.assertIsInstance(health["pid"], int)

                    first = connect(port=port, timeout=10)
                    second = connect(port=port, timeout=10)
                    self.assertTrue(first.ping()["pong"])
                    self.assertTrue(second.ping()["pong"])
                    self.assertIn("layout.find", first.action_names())
                    trace_id = first.last_trace_id
                    self.assertIsInstance(trace_id, str)
                    self.assertEqual(second.last_trace_id, trace_id)

                    stopped = second.shutdown()
                    self.assertTrue(stopped["stopping"])
                    self.assertEqual(proc.wait(timeout=20), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
