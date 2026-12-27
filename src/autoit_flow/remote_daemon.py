"""Command-line entry point for the optional hot Runtime daemon.

Run once in an interactive desktop session::

    python -m autoit_flow.remote_daemon --port 5555

Other Python processes then connect with ``autoit_flow.remote.connect()`` and
share the same Runtime (models, caches, AutoIt config and layout element ids).
"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m autoit_flow.remote_daemon",
        description="Run one long-lived AutoIt Flow Runtime for cross-script reuse (remotefunc RPC).",
    )
    parser.add_argument("--port", type=int, default=None,
                        help="RPC port (default: AF_REMOTE_PORT or 5555)")
    parser.add_argument("--data-dir", default=None,
                        help="Runtime data directory (default: AF_HOME or %%APPDATA%%\\autoit-flow)")
    parser.add_argument("--autoit", default=None,
                        help="Path to AutoIt3.exe (default: config / AF_AUTOIT / bundled / detected)")
    args = parser.parse_args(argv)

    from .errors import AfError
    from .remote_service import serve

    try:
        serve(port=args.port, data_dir=args.data_dir, autoit_path=args.autoit)
    except AfError as exc:
        print(f"autoit-flow remote daemon: {exc.code}: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
