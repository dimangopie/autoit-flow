"""Synchronous bridge to the AutoIt3 executor script."""

from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from .errors import AfError


def default_dispatch_script() -> Path:
    env = os.environ.get("AF_DISPATCH")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent / "au3" / "dispatch.au3"


class ExecutorClient:
    def __init__(self, autoit_path: str, dispatch_script: str | Path | None, tmp_dir: str | Path,
                 timeout_ms: int = 15000):
        if not autoit_path or not str(autoit_path).strip():
            raise AfError("EXECUTOR_ERROR", "ExecutorClient requires autoit_path")
        self.autoit_path = str(autoit_path)
        self.dispatch_script = Path(dispatch_script) if dispatch_script else default_dispatch_script()
        self.tmp_dir = Path(tmp_dir)
        self.timeout_ms = int(timeout_ms)

    def call(self, command: str, params: dict[str, Any] | None = None, *, timeout_ms: int | None = None) -> Any:
        if not Path(self.autoit_path).exists():
            raise AfError("EXECUTOR_ERROR", f"AutoIt3.exe not found at {self.autoit_path}",
                          hint="Set config autoItPath or environment variable AF_AUTOIT to the AutoIt3.exe location.")
        if not self.dispatch_script.exists():
            raise AfError("EXECUTOR_ERROR", f"executor dispatch script not found at {self.dispatch_script}")
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        request_id = str(uuid.uuid4())
        request_file = self.tmp_dir / f"af-req-{request_id}.json"
        response_file = self.tmp_dir / f"af-res-{request_id}.json"
        request_body = json.dumps({"id": request_id, "command": command, "params": params or {}},
                                  ensure_ascii=True, separators=(",", ":"))
        request_file.write_text(request_body, encoding="utf-8")
        try:
            response_file.unlink(missing_ok=True)
        except OSError:
            pass
        timeout_s = (timeout_ms if timeout_ms is not None else self.timeout_ms) / 1000.0
        try:
            try:
                proc = subprocess.Popen(
                    [self.autoit_path, "/ErrorStdOut", str(self.dispatch_script), str(request_file), str(response_file)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                try:
                    stdout, stderr = proc.communicate(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.communicate(timeout=1)
                    except Exception:
                        pass
                    raise AfError("TIMEOUT", f"executor command '{command}' timed out after {int(timeout_s * 1000)} ms")
            except FileNotFoundError as exc:
                raise AfError("EXECUTOR_ERROR", f"failed to spawn AutoIt executor: {exc}", details={"command": command}) from exc
            if proc.returncode != 0:
                diag = " | ".join(x.strip() for x in (stderr, stdout) if x and x.strip())
                raise AfError("EXECUTOR_ERROR",
                              f"AutoIt executor exited with code {proc.returncode}{': ' + diag if diag else ''}",
                              details={"command": command, "exitCode": proc.returncode,
                                       "stderr": (stderr or "")[:2000], "stdout": (stdout or "")[:2000]})
            if not response_file.exists():
                raise AfError("EXECUTOR_ERROR", f"AutoIt executor produced no response file for '{command}'",
                              details={"stderr": (stderr or "")[:2000]})
            raw = response_file.read_text(encoding="utf-8-sig")
            try:
                parsed = json.loads(raw)
            except Exception as exc:
                raise AfError("EXECUTOR_ERROR", f"invalid JSON in executor response for '{command}': {exc}",
                              details={"responseHead": raw[:500]}) from exc
            if not isinstance(parsed, dict):
                raise AfError("EXECUTOR_ERROR", f"malformed executor response for '{command}'")
            if parsed.get("ok") is True:
                return parsed.get("data")
            error = parsed.get("error") or {}
            code = error.get("code") if isinstance(error, dict) else None
            message = error.get("message") if isinstance(error, dict) else None
            raise AfError(code or "EXECUTOR_ERROR", message or f"executor command '{command}' failed",
                          details={"command": command})
        finally:
            for path in (request_file, response_file):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def close(self) -> None:
        return None
