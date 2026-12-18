"""Local web server for Antigravity Remote.

Listens strictly on 127.0.0.1:8765. Serves the mobile-first PWA UI,
streams live transcript/status events over WebSocket, and forwards
prompts to Antigravity IDE via CDP (127.0.0.1:9222).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
from logging.handlers import RotatingFileHandler
from typing import Any

from aiohttp import WSMsgType, web

import cdp_injector
import config
from transcript_watcher import TranscriptWatcher

logger = logging.getLogger("antigravity_remote.server")


def setup_logging() -> None:
    """Configure file logging to logs/app.log (and stderr when attached)."""
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        config.LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    if sys.stderr is not None:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(fmt)
        root.addHandler(stream_handler)


def write_pid_file() -> None:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    config.PID_FILE.write_text(str(os.getpid()), encoding="ascii")


def remove_pid_file() -> None:
    try:
        if config.PID_FILE.exists():
            current = config.PID_FILE.read_text(encoding="ascii").strip()
            if current == str(os.getpid()):
                config.PID_FILE.unlink()
    except OSError:
        pass


@web.middleware
async def security_headers_middleware(
    request: web.Request, handler: web.Handler
) -> web.StreamResponse:
    resp = await handler(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self' ws: wss:; "
        "img-src 'self' data:"
    )
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


class RemoteAppState:
    """Shared state for connected WebSocket clients, watcher, and CDP health."""

    def __init__(self) -> None:
        self.clients: set[web.WebSocketResponse] = set()
        self.watcher = TranscriptWatcher(on_event=self.broadcast)
        self.cdp_health: dict[str, Any] = {
            "reachable": False,
            "matched_input_selector": None,
            "matched_submit_selector": None,
            "error": "Not checked yet",
        }
        self._cdp_task: asyncio.Task[None] | None = None

    async def broadcast(self, payload: dict[str, Any]) -> None:
        if not self.clients:
            return
        encoded = json.dumps(payload, ensure_ascii=False)
        stale: list[web.WebSocketResponse] = []
        for ws in list(self.clients):
            try:
                await ws.send_str(encoded)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.clients.discard(ws)

    def public_cdp_status(self) -> dict[str, Any]:
        return {
            "reachable": bool(self.cdp_health.get("reachable")),
            "ready": bool(
                self.cdp_health.get("reachable")
                and self.cdp_health.get("matched_input_selector")
            ),
            "target_title": (self.cdp_health.get("matched_target") or {}).get("title"),
            "input_selector": self.cdp_health.get("matched_input_selector"),
            "error": self.cdp_health.get("error"),
        }

    async def refresh_cdp_health(self) -> dict[str, Any]:
        prev_public = self.public_cdp_status()
        self.cdp_health = await cdp_injector.check_cdp_health(timeout=2.5)
        new_public = self.public_cdp_status()
        if new_public != prev_public:
            await self.broadcast({"event": "cdp_status", "cdp": new_public})
        return new_public

    async def _cdp_poll_loop(self) -> None:
        while True:
            try:
                await self.refresh_cdp_health()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("CDP health poll error: %s", exc)
            await asyncio.sleep(config.CDP_STATUS_POLL_INTERVAL)

    async def start(self) -> None:
        await self.watcher.start()
        self._cdp_task = asyncio.create_task(
            self._cdp_poll_loop(), name="cdp-health-poller"
        )

    async def stop(self) -> None:
        if self._cdp_task is not None:
            self._cdp_task.cancel()
            try:
                await self._cdp_task
            except asyncio.CancelledError:
                pass
            self._cdp_task = None
        await self.watcher.stop()
        for ws in list(self.clients):
            await ws.close()
        self.clients.clear()


def build_app() -> web.Application:
    config.assert_localhost_only()
    app = web.Application(middlewares=[security_headers_middleware])
    state = RemoteAppState()
    app["state"] = state

    async def on_startup(_app: web.Application) -> None:
        write_pid_file()
        await state.start()
        logger.info(
            "Antigravity Remote listening on http://%s:%d (PID %d)",
            config.SERVER_HOST,
            config.SERVER_PORT,
            os.getpid(),
        )

    async def on_cleanup(_app: web.Application) -> None:
        await state.stop()
        remove_pid_file()
        logger.info("Antigravity Remote stopped cleanly.")

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(config.STATIC_DIR / "index.html")

    async def manifest(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(
            config.STATIC_DIR / "manifest.json",
            headers={"Content-Type": "application/manifest+json"},
        )

    async def api_status(_request: web.Request) -> web.Response:
        snap = state.watcher.snapshot()
        return web.json_response(
            {
                "agent_status": snap["status"],
                "conversation_id": snap["conversation_id"],
                "cdp": state.public_cdp_status(),
            }
        )

    async def api_history(_request: web.Request) -> web.Response:
        snap = state.watcher.snapshot()
        snap["cdp"] = state.public_cdp_status()
        return web.json_response(snap)

    async def api_send(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response(
                {"ok": False, "error": "Invalid JSON request body"}, status=400
            )
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return web.json_response(
                {"ok": False, "error": "Prompt cannot be empty"}, status=400
            )
        try:
            result = await cdp_injector.send_prompt(prompt)
            logger.info(
                "Injected prompt (%d chars) via %s",
                len(prompt),
                result.get("submitted_via"),
            )
            return web.json_response(result)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except ConnectionError as exc:
            await state.refresh_cdp_health()
            return web.json_response({"ok": False, "error": str(exc)}, status=503)
        except Exception as exc:
            logger.exception("Failed to inject prompt via CDP")
            await state.refresh_cdp_health()
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30.0)
        await ws.prepare(request)
        state.clients.add(ws)
        try:
            init_payload = state.watcher.snapshot()
            init_payload["event"] = "init"
            init_payload["cdp"] = state.public_cdp_status()
            await ws.send_str(json.dumps(init_payload, ensure_ascii=False))

            async for msg in ws:
                if msg.type == WSMsgType.TEXT and msg.data == "ping":
                    await ws.send_str("pong")
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            state.clients.discard(ws)
        return ws

    app.router.add_get("/", index)
    app.router.add_get("/manifest.json", manifest)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/history", api_history)
    app.router.add_post("/api/send", api_send)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static", config.STATIC_DIR, show_index=False)
    return app


def main() -> None:
    setup_logging()
    config.assert_localhost_only()
    app = build_app()

    # Ensure clean Ctrl+C / SIGTERM shutdown on Windows
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        except Exception:
            pass

    web.run_app(
        app,
        host=config.SERVER_HOST,
        port=config.SERVER_PORT,
        print=None,
        access_log=None,
    )


if __name__ == "__main__":
    main()
