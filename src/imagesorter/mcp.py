"""ImageSorter for Claude Desktop: a Model Context Protocol server over stdio.

Claude Desktop starts this (ImageSorter-mcp.exe, or `python -m imagesorter.mcp`)
and talks JSON-RPC to it, one message per line, on stdin and stdout. The tools
are in claude.py; they read the index directly, so ImageSorter itself does not
need to be open. Whether Claude may use them at all, and whether it may see
pictures and folders, is set in ImageSorter's Settings and checked on every call.

With --nas ADDRESS (and the key in IMAGESORTER_NAS_KEY), the library is the one of ImageSorter on
a NAS: each tool call is sent there (claude.Remote), and the NAS's own switches apply.

Nothing but protocol messages may go to stdout: logs go to logs/mcp.log.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import BinaryIO

from imagesorter import __version__

log = logging.getLogger("imagesorter.mcp")

# Newest first. A client asking for one of these gets it; any other gets the newest.
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = (
    "ImageSorter indexes the user's own photos and videos on their PC. Use search to find them by what is in the "
    "picture, what is said or happens in a video, people's names, places and dates; get_item for everything about "
    "one; library_overview first if unsure what is there. Ids from one tool work in the others. Videos come with "
    "the second that matches (at_s). Answer with dates, places and file names so the user can find the item in "
    "ImageSorter. get_picture only works if the user allowed pictures in ImageSorter's Settings."
)

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603


class Server:
    def __init__(self, data_dir: Path, remote=None) -> None:
        self.data_dir = Path(data_dir)
        self.remote = remote            # claude.Remote: the library is on a NAS
        self._local = None

    @property
    def local(self):
        if self._local is None:
            from imagesorter.claude import Local

            self._local = Local(self.data_dir)
        return self._local

    # -- one message -------------------------------------------------------------------
    def handle(self, msg) -> dict | list | None:
        """The answer to one message (or a batch), or None for notifications."""
        if isinstance(msg, list):
            out = [r for r in (self.handle(m) for m in msg) if r is not None]
            return out or None
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and "method" not in msg and ("result" in msg or "error" in msg):
                return None     # an answer to a request of ours; we send none
            return _error(msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "Invalid request")
        method, params, mid = msg["method"], msg.get("params") or {}, msg.get("id")
        if "id" not in msg:     # a notification (initialized, cancelled, ...): nothing to answer
            return None
        try:
            if method == "initialize":
                result = self.initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.tools()}
            elif method == "tools/call":
                result = self.call(params)
            elif method in ("resources/list", "prompts/list"):
                result = {method.split("/")[0]: []}
            elif method == "resources/templates/list":
                result = {"resourceTemplates": []}
            else:
                return _error(mid, METHOD_NOT_FOUND, f"Method not found: {method}")
        except _ParamsError as e:
            return _error(mid, INVALID_PARAMS, str(e))
        except Exception as e:  # noqa: BLE001 - one bad request must not stop the server
            log.exception("%s failed", method)
            return _error(mid, INTERNAL_ERROR, f"{type(e).__name__}: {e}")
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def initialize(self, params: dict) -> dict:
        asked = params.get("protocolVersion")
        version = asked if asked in VERSIONS else VERSIONS[0]
        client = params.get("clientInfo") or {}
        log.info("client %s %s, protocol %s (asked %s)", client.get("name"), client.get("version"), version, asked)
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "imagesorter", "title": "ImageSorter", "version": __version__},
            "instructions": INSTRUCTIONS,
        }

    def tools(self) -> list[dict]:
        from imagesorter.claude import TOOLS, RemoteError

        if self.remote is not None:
            try:
                return self.remote.tools()      # the NAS's own, if it runs another version
            except (RemoteError, KeyError, TypeError) as e:
                log.warning("tools from the NAS: %s", e)
        return TOOLS

    def call(self, params: dict) -> dict:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            raise _ParamsError("tools/call needs a name and an arguments object")
        from imagesorter.claude import TOOL_NAMES, RemoteError, call

        if self.remote is not None:
            log.info("tool %s on %s", name, self.remote.url)
            try:
                return self.remote.call(name, args)
            except RemoteError as e:
                return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        if name not in TOOL_NAMES:
            raise _ParamsError(f"Unknown tool: {name}")
        if not self.local.exists():
            return {"content": [{"type": "text", "text": "ImageSorter has no library on this PC yet. Ask the user to "
                                                          "open ImageSorter and add their photo folders."}],
                    "isError": True}
        log.info("tool %s", name)
        return call(self.local, name, args).as_mcp()

    # -- the loop ----------------------------------------------------------------------
    def serve(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        for raw in stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                reply = _error(None, PARSE_ERROR, "Parse error")
            else:
                reply = self.handle(msg)
            if reply is not None:
                stdout.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
                stdout.flush()
        if self._local is not None:
            self._local.close()


class _ParamsError(Exception):
    pass


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _setup_logging(data_dir: Path) -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    try:
        (data_dir / "logs").mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(data_dir / "logs" / "mcp.log", maxBytes=1_000_000,
                                                       backupCount=2, encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler(sys.stderr)   # Claude Desktop keeps stderr in its own log
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ImageSorter-mcp",
                                description="ImageSorter for Claude Desktop (an MCP server on stdin and stdout)")
    p.add_argument("--data-dir", type=Path, default=None, help="the folder with ImageSorter's index")
    p.add_argument("--nas", default=None, metavar="ADDRESS",
                   help="ask ImageSorter on a NAS (http://nas:47390) instead; the key goes in IMAGESORTER_NAS_KEY")
    p.add_argument("--version", action="version", version=f"ImageSorter {__version__}")
    p.add_argument("--remove-from-claude-desktop", action="store_true",
                   help="take ImageSorter out of Claude Desktop's settings and exit (the uninstaller runs this)")
    args = p.parse_args(argv)
    if args.remove_from_claude_desktop:
        from imagesorter.claude import remove_from_desktop

        for path in remove_from_desktop():
            print(f"Removed from {path}", file=sys.stderr)
        return 0

    from imagesorter.paths import default_data_dir

    data_dir = (args.data_dir or default_data_dir()).expanduser().resolve()
    _setup_logging(data_dir)
    log.info("ImageSorter %s MCP server starting, data in %s", __version__, data_dir)
    # Keep stdout for the protocol alone: anything printed by accident goes to stderr.
    out = sys.stdout.buffer
    sys.stdout = sys.stderr
    remote = None
    if args.nas:
        import os

        from imagesorter.claude import KEY_ENV, Remote, RemoteError

        try:
            remote = Remote(args.nas, os.environ.get(KEY_ENV, ""))
        except RemoteError as e:
            print(e, file=sys.stderr)
            return 2
        log.info("asking ImageSorter on %s", remote.url)
    try:
        Server(data_dir, remote).serve(sys.stdin.buffer, out)
    except KeyboardInterrupt:
        pass
    log.info("stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
