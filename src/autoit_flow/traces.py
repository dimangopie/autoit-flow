"""Daily JSONL trace store for API calls and flow steps."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import get_paths
from .errors import AfError

MAX_TRACE_DATA_CHARS = 4000


def summarize_trace_data(data: Any, max_chars: int = MAX_TRACE_DATA_CHARS) -> Any:
    if data is None:
        return None
    try:
        text = json.dumps(data, ensure_ascii=False, default=str)
    except Exception:
        return {"_truncated": True, "preview": str(data)[:500]}
    if len(text) <= max_chars:
        return data
    return {"_truncated": True, "chars": len(text), "preview": text[: max(200, max_chars - 200)]}


class TraceStore:
    def __init__(self, data_dir: str | Path | None = None):
        self.paths = get_paths(data_dir)
        self._lock = threading.RLock()

    def trace_file(self, dt: datetime | None = None) -> Path:
        dt = dt or datetime.now()
        return self.paths["tracesDir"] / f"{dt.strftime('%Y-%m-%d')}.jsonl"

    def list_files(self) -> list[Path]:
        directory = self.paths["tracesDir"]
        if not directory.exists():
            return []
        return sorted(p for p in directory.iterdir() if p.is_file() and len(p.name) == 16 and p.name.endswith(".jsonl"))

    def append(self, entry: dict[str, Any]) -> None:
        dt = datetime.now()
        file = self.trace_file(dt)
        file.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
        with self._lock:
            with file.open("a", encoding="utf-8") as handle:
                handle.write(line)

    def read_all(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for file in self.list_files():
            try:
                text = file.read_text(encoding="utf-8-sig")
            except OSError:
                continue
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except Exception:
                    continue
                if isinstance(parsed, dict) and isinstance(parsed.get("traceId"), str):
                    entries.append(parsed)
        return entries

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        entries = self.read_all()
        entries.sort(key=lambda e: str(e.get("ts", "")))
        n = max(0, int(limit))
        return list(reversed(entries[-n:])) if n else []

    def find(self, trace_id: str) -> list[dict[str, Any]]:
        entries = [e for e in self.read_all() if e.get("traceId") == trace_id]
        entries.sort(key=lambda e: str(e.get("ts", "")))
        return entries

    def export(self, trace_id: str, output: str | Path | None = None) -> dict[str, Any]:
        entries = self.find(trace_id)
        if not entries:
            raise AfError("TARGET_NOT_FOUND", f"Trace not found: {trace_id}",
                          hint="Use Runtime.traces.recent() to see recent trace IDs.", details={"traceId": trace_id})
        target = Path(output) if output else self.paths["tracesDir"] / "exports" / f"{trace_id}.json"
        target = target.expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        exported_at = datetime.now().isoformat()
        target.write_text(json.dumps({"traceId": trace_id, "exportedAt": exported_at, "entries": entries},
                                     ensure_ascii=False, indent=2), encoding="utf-8")
        return {"traceId": trace_id, "path": str(target), "entries": len(entries), "exportedAt": exported_at}

