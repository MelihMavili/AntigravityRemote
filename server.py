"""Local web server for Antigravity Remote.

Listens strictly on 127.0.0.1:8765. Serves the mobile-first PWA UI,
streams live transcript/status/approval events over WebSocket, forwards
prompts and approval clicks to Antigravity IDE via CDP (127.0.0.1:9222),
manages visual screenshots/reports, and proxies local dev web apps.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import sys
from logging.handlers import RotatingFileHandler
from typing import Any

import aiohttp
from aiohttp import WSMsgType, web

import cdp_injector
import config
import report_manager
import window_capture
from providers import (
    AntigravityProvider,
    BaseProvider,
    ChatGPTWebProvider,
    ClaudeCodeProvider,
    CodexCLIProvider,
    OpenCodeProvider,
)

logger = logging.getLogger("antigravity_remote.server")

_COMMON_DEV_PORTS = (3000, 3001, 4173, 5000, 5173, 5174, 8000, 8080, 8888, 9000)
_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-encoding",
    "content-length",
}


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
    resp.headers["Referrer-Policy"] = "no-referrer"

    # Proxied local dev apps and inline reports need to render inside our own UI frames
    if request.path.startswith("/preview/"):
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        return resp

    if request.path.startswith("/api/reports/") or request.path.startswith("/api/session-artifacts/"):
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
        )
        return resp

    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        "connect-src 'self' ws: wss:; "
        "img-src 'self' data: blob:; "
        "frame-src 'self'"
    )
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif request.path == "/" or request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


async def _is_local_port_open(port: int, timeout: float = 0.25) -> bool:
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", port), timeout=timeout
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


class RemoteAppState:
    """Shared state managing WebSocket clients and active coding-agent provider."""

    def __init__(
        self,
        opencode_base_url: str | None = None,
        claude_bin_override: list[str] | None = None,
        codex_bin_override: list[str] | None = None,
    ) -> None:
        self.clients: set[web.WebSocketResponse] = set()
        self.providers: dict[str, BaseProvider] = {
            "antigravity": AntigravityProvider(on_event=self.on_provider_event),
            "opencode": OpenCodeProvider(
                on_event=self.on_provider_event, base_url=opencode_base_url
            ),
            "claude_code": ClaudeCodeProvider(
                on_event=self.on_provider_event, bin_override=claude_bin_override
            ),
            "codex_cli": CodexCLIProvider(
                on_event=self.on_provider_event, bin_override=codex_bin_override
            ),
            "chatgpt_web": ChatGPTWebProvider(on_event=self.on_provider_event),
        }
        default_p = os.environ.get("REMOTE_DEFAULT_PROVIDER", "antigravity").strip().lower()
        self.active_provider_id: str = (
            default_p if default_p in self.providers else "antigravity"
        )

    @property
    def active_provider(self) -> BaseProvider:
        return self.providers[self.active_provider_id]

    def list_providers(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pid, prov in self.providers.items():
            h = prov.public_health()
            out.append(
                {
                    "id": pid,
                    "name": prov.display_name,
                    "prefix": prov.badge_prefix,
                    "active": pid == self.active_provider_id,
                    "reachable": bool(h.get("reachable")),
                    "ready": bool(h.get("ready")),
                    "error": h.get("error"),
                }
            )
        return out

    def build_init_payload(self) -> dict[str, Any]:
        prov = self.active_provider
        snap = prov.snapshot()
        snap["event"] = "init"
        snap["provider"] = self.active_provider_id
        snap["provider_name"] = prov.display_name
        snap["providers"] = self.list_providers()
        snap["cdp"] = prov.public_health()
        snap["actions"] = prov.get_cached_actions()
        return snap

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

    async def on_provider_event(self, provider_id: str, payload: dict[str, Any]) -> None:
        if payload.get("event") == "cdp_status":
            await self.broadcast(
                {
                    "event": "providers",
                    "active": self.active_provider_id,
                    "providers": self.list_providers(),
                }
            )
        if provider_id == self.active_provider_id:
            await self.broadcast(payload)

    async def switch_provider(self, provider_id: str) -> dict[str, Any]:
        if provider_id not in self.providers:
            raise ValueError(f"Unknown provider: {provider_id!r}")
        self.active_provider_id = provider_id
        await self.active_provider.refresh_health()
        init_payload = self.build_init_payload()
        await self.broadcast(init_payload)
        return init_payload

    async def start(self) -> None:
        report_manager.ensure_dirs()
        for prov in self.providers.values():
            await prov.start()

    async def stop(self) -> None:
        for prov in self.providers.values():
            await prov.stop()
        for ws in list(self.clients):
            await ws.close()
        self.clients.clear()


def build_app(
    opencode_base_url: str | None = None,
    claude_bin_override: list[str] | None = None,
    codex_bin_override: list[str] | None = None,
) -> web.Application:
    config.assert_localhost_only()
    app = web.Application(middlewares=[security_headers_middleware])
    state = RemoteAppState(
        opencode_base_url=opencode_base_url,
        claude_bin_override=claude_bin_override,
        codex_bin_override=codex_bin_override,
    )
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
        prov = state.active_provider
        snap = prov.snapshot()
        return web.json_response(
            {
                "provider": state.active_provider_id,
                "provider_name": prov.display_name,
                "providers": state.list_providers(),
                "agent_status": snap["status"],
                "conversation_id": snap["conversation_id"],
                "cdp": prov.public_health(),
                "pending_actions_count": len(prov.get_cached_actions()),
            }
        )

    async def api_providers(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": True,
                "active": state.active_provider_id,
                "providers": state.list_providers(),
            }
        )

    async def api_switch_provider(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response(
                {"ok": False, "error": "Invalid JSON request body"}, status=400
            )
        pid = str(body.get("provider") or "").strip().lower()
        try:
            init_payload = await state.switch_provider(pid)
            logger.info("Switched active provider to: %s", pid)
            return web.json_response({"ok": True, "active": pid, "state": init_payload})
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def api_models(_request: web.Request) -> web.Response:
        prov = state.active_provider
        models = await prov.list_models()
        return web.json_response(
            {
                "ok": True,
                "provider": prov.id,
                "selected": prov.get_selected_model(),
                "effort": prov.get_selected_effort(),
                "efforts": prov.get_effort_options(),
                "models": models,
            }
        )

    async def api_set_model(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response(
                {"ok": False, "error": "Invalid JSON request body"}, status=400
            )
        model_id = str(body.get("model") or "").strip()
        effort = str(body.get("effort") or "").strip()
        prov = state.active_provider
        try:
            selected = await prov.set_model(model_id, effort=effort)
            logger.info("[%s] Selected model: %r (effort=%r)", prov.id, selected or "default", effort or "default")
            return web.json_response(
                {
                    "ok": True,
                    "provider": prov.id,
                    "selected": selected,
                    "effort": prov.get_selected_effort(),
                }
            )
        except ConnectionError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=503)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def api_projects(_request: web.Request) -> web.Response:
        prov = state.active_provider
        projects = await prov.list_projects()
        return web.json_response(
            {
                "ok": True,
                "provider": prov.id,
                "selected": prov.get_selected_project(),
                "projects": projects,
            }
        )

    async def api_set_project(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response(
                {"ok": False, "error": "Invalid JSON request body"}, status=400
            )
        directory = str(body.get("directory") or "").strip()
        if not directory:
            return web.json_response(
                {"ok": False, "error": "Directory path is required"}, status=400
            )
        prov = state.active_provider
        try:
            selected = await prov.set_project(directory)
            logger.info("[%s] Switched project directory: %s", prov.id, selected)
            return web.json_response({"ok": True, "provider": prov.id, "selected": selected})
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    async def api_history(_request: web.Request) -> web.Response:
        prov = state.active_provider
        snap = prov.snapshot()
        snap["provider"] = state.active_provider_id
        snap["cdp"] = prov.public_health()
        snap["actions"] = prov.get_cached_actions()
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
        prov = state.active_provider
        try:
            result = await prov.send_prompt(prompt)
            logger.info(
                "[%s] Sent prompt (%d chars) via %s",
                prov.id,
                len(prompt),
                result.get("submitted_via"),
            )
            return web.json_response(result)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except ConnectionError as exc:
            await prov.refresh_health()
            return web.json_response({"ok": False, "error": str(exc)}, status=503)
        except Exception as exc:
            logger.exception("Failed to send prompt via %s", prov.id)
            await prov.refresh_health()
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

    async def api_actions(_request: web.Request) -> web.Response:
        actions = await state.active_provider.refresh_actions()
        return web.json_response({"ok": True, "actions": actions})

    async def api_click_action(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response(
                {"ok": False, "error": "Invalid JSON request body"}, status=400
            )
        label = str(body.get("label") or "").strip()
        index = int(body.get("index", 0))
        action_id = body.get("action_id")
        if not label:
            return web.json_response(
                {"ok": False, "error": "Button label is required"}, status=400
            )
        prov = state.active_provider
        try:
            res = await prov.click_action(
                label=label,
                index=index,
                action_id=str(action_id) if action_id is not None else None,
            )
            logger.info("[%s] Clicked action button: %r (index=%d)", prov.id, label, index)
            return web.json_response(res)
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except ConnectionError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=503)
        except Exception as exc:
            await prov.refresh_actions()
            return web.json_response({"ok": False, "error": str(exc)}, status=409)

    async def _capture_frame_bytes(scope: str, hwnd: int | None = None) -> bytes:
        if scope in {"ide", "chat"}:
            return await cdp_injector.capture_screenshot(scope=scope)
        if scope == "desktop":
            return await asyncio.to_thread(window_capture.capture_fullscreen)
        if scope == "window":
            if hwnd is None:
                raise ValueError("Window handle (hwnd) is required for window capture")
            return await asyncio.to_thread(window_capture.capture_window, hwnd)
        raise ValueError(f"Unsupported capture scope: {scope!r}")

    async def api_list_windows(_request: web.Request) -> web.Response:
        try:
            windows = await asyncio.to_thread(window_capture.list_windows)
            return web.json_response({"ok": True, "windows": windows})
        except Exception as exc:
            logger.exception("Failed to list Windows desktop windows")
            return web.json_response({"ok": False, "error": str(exc)}, status=500)

    async def api_live_frame(request: web.Request) -> web.StreamResponse:
        scope = request.query.get("scope", "ide").strip().lower()
        hwnd_raw = request.query.get("hwnd", "").strip()
        hwnd = int(hwnd_raw) if hwnd_raw.isdigit() else None
        try:
            png_bytes = await _capture_frame_bytes(scope, hwnd)
            return web.Response(
                body=png_bytes,
                headers={
                    "Content-Type": "image/png",
                    "Cache-Control": "no-store",
                },
            )
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except ConnectionError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=503)
        except Exception as exc:
            logger.debug("Live frame capture failed (%s): %s", scope, exc)
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

    async def api_capture_screenshot(request: web.Request) -> web.Response:
        scope = "ide"
        hwnd: int | None = None
        try:
            body = await request.json()
            if isinstance(body, dict):
                if body.get("scope") in {"ide", "chat", "desktop", "window"}:
                    scope = str(body["scope"])
                if body.get("hwnd") is not None:
                    hwnd = int(body["hwnd"])
        except Exception:
            pass
        try:
            png_bytes = await _capture_frame_bytes(scope, hwnd)
            label = f"win_{hwnd}" if scope == "window" and hwnd else scope
            meta = report_manager.save_screenshot(png_bytes, scope=label)
            logger.info("Captured %s screenshot: %s", label, meta["filename"])
            return web.json_response({"ok": True, "screenshot": meta})
        except ValueError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)
        except ConnectionError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=503)
        except Exception as exc:
            logger.exception("Screenshot capture failed")
            return web.json_response({"ok": False, "error": str(exc)}, status=502)

    async def api_list_screenshots(_request: web.Request) -> web.Response:
        return web.json_response(
            {"ok": True, "screenshots": report_manager.list_screenshots()}
        )

    async def api_get_screenshot(request: web.Request) -> web.StreamResponse:
        filename = request.match_info["filename"]
        path = report_manager.get_screenshot_path(filename)
        if path is None:
            return web.json_response({"ok": False, "error": "Not found"}, status=404)
        return web.FileResponse(path, headers={"Content-Type": "image/png"})

    async def api_list_reports(_request: web.Request) -> web.Response:
        conv_id = state.active_provider.snapshot().get("conversation_id")
        return web.json_response(
            {"ok": True, "reports": report_manager.list_reports(conversation_id=conv_id)}
        )

    async def api_get_session_media(request: web.Request) -> web.StreamResponse:
        filename = request.match_info["filename"]
        conv_id = state.active_provider.snapshot().get("conversation_id")
        path = report_manager.get_session_media_path(conv_id, filename)
        if path is None:
            return web.json_response({"ok": False, "error": "Not found"}, status=404)
        ext = path.suffix.lower()
        ctype = (
            "image/svg+xml"
            if ext == ".svg"
            else ("image/jpeg" if ext in {".jpg", ".jpeg"} else ("image/webp" if ext == ".webp" else "image/png"))
        )
        return web.FileResponse(path, headers={"Content-Type": ctype})

    async def api_get_session_artifact(request: web.Request) -> web.StreamResponse:
        filename = request.match_info["filename"]
        conv_id = state.active_provider.snapshot().get("conversation_id")
        path = report_manager.get_session_artifact_path(conv_id, filename)
        if path is None:
            return web.json_response({"ok": False, "error": "Artifact not found"}, status=404)
        if path.suffix.lower() == ".html":
            headers = {"Content-Type": "text/html; charset=utf-8"}
            if request.query.get("download") == "1":
                headers["Content-Disposition"] = f'attachment; filename="{path.name}"'
            return web.FileResponse(path, headers=headers)

        # Render Markdown artifact cleanly as dark-mode HTML with embedded sibling images
        md_text = path.read_text(encoding="utf-8", errors="replace")
        title = path.stem.replace("_", " ").replace("-", " ").title()
        html_out = report_manager.render_markdown_to_html_page(
            md_text, title=title, conv_dir=path.parent
        )
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if request.query.get("download") == "1":
            headers["Content-Disposition"] = f'attachment; filename="{path.stem}.html"'
        return web.Response(text=html_out, headers=headers)

    async def api_generate_report(request: web.Request) -> web.Response:
        title = ""
        capture_fresh = True
        selected_shots: list[str] | None = None
        try:
            body = await request.json()
            if isinstance(body, dict):
                title = str(body.get("title") or "").strip()
                if "capture_fresh" in body:
                    capture_fresh = bool(body["capture_fresh"])
                if isinstance(body.get("screenshots"), list) and body["screenshots"]:
                    selected_shots = [str(x) for x in body["screenshots"]]
        except Exception:
            pass

        if capture_fresh and state.providers["antigravity"].public_health().get("reachable"):
            try:
                png = await cdp_injector.capture_screenshot(scope="ide")
                fresh_meta = report_manager.save_screenshot(png, scope="ide")
                if selected_shots is not None:
                    selected_shots = [fresh_meta["filename"], *selected_shots]
            except Exception as exc:
                logger.warning("Fresh screenshot skipped during report generation: %s", exc)

        snap = state.active_provider.snapshot()
        meta = report_manager.generate_visual_report(
            snap, title=title, screenshot_filenames=selected_shots
        )
        logger.info("Generated visual report: %s", meta["id"])
        return web.json_response({"ok": True, "report": meta})

    async def api_get_report(request: web.Request) -> web.StreamResponse:
        report_id = request.match_info["report_id"]
        path = report_manager.get_report_path(report_id)
        if path is None:
            return web.json_response({"ok": False, "error": "Report not found"}, status=404)
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if request.query.get("download") == "1":
            headers["Content-Disposition"] = f'attachment; filename="{report_id}.html"'
        return web.FileResponse(path, headers=headers)

    async def api_preview_ports(_request: web.Request) -> web.Response:
        checks = await asyncio.gather(
            *(_is_local_port_open(p) for p in _COMMON_DEV_PORTS)
        )
        open_ports = [
            {"port": port, "url": f"/preview/{port}/"}
            for port, is_open in zip(_COMMON_DEV_PORTS, checks)
            if is_open and port not in config.PREVIEW_BLOCKED_PORTS
        ]
        return web.json_response({"ok": True, "ports": open_ports})

    async def preview_proxy(request: web.Request) -> web.StreamResponse:
        """Reverse-proxy a local web dev server strictly on 127.0.0.1:{port}."""
        try:
            port = int(request.match_info["port"])
        except ValueError:
            return web.json_response({"ok": False, "error": "Invalid port"}, status=400)

        if (
            port < config.PREVIEW_MIN_PORT
            or port > config.PREVIEW_MAX_PORT
            or port in config.PREVIEW_BLOCKED_PORTS
        ):
            return web.json_response(
                {"ok": False, "error": f"Port {port} is not allowed for preview"},
                status=403,
            )

        tail = request.match_info.get("tail", "")
        qs = f"?{request.query_string}" if request.query_string else ""
        target_url = f"http://127.0.0.1:{port}/{tail}{qs}"

        fwd_headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in _HOP_BY_HOP_HEADERS
        }
        body = await request.read()
        timeout = aiohttp.ClientTimeout(total=15.0)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.request(
                    request.method,
                    target_url,
                    headers=fwd_headers,
                    data=body if body else None,
                    allow_redirects=False,
                ) as upstream:
                    resp_headers = {
                        k: v
                        for k, v in upstream.headers.items()
                        if k.lower() not in _HOP_BY_HOP_HEADERS
                    }
                    # Rewrite root-relative redirects so they stay under /preview/{port}
                    loc = resp_headers.get("Location") or resp_headers.get("location")
                    if loc and loc.startswith("/"):
                        resp_headers["Location"] = f"/preview/{port}{loc}"
                    data = await upstream.read()
                    ctype = (
                        resp_headers.get("Content-Type")
                        or resp_headers.get("content-type")
                        or ""
                    ).lower()
                    if "text/html" in ctype:
                        try:
                            html_text = data.decode("utf-8", errors="replace")
                            prefix = f"/preview/{port}/"
                            # Rewrite root-relative src/href/action="/..." (but not "//...")
                            html_text = re.sub(
                                r'''(\b(?:href|src|action)\s*=\s*["'])/(?!/)''',
                                rf"\1{prefix}",
                                html_text,
                                flags=re.IGNORECASE,
                            )
                            data = html_text.encode("utf-8")
                        except Exception:
                            pass
                    return web.Response(
                        status=upstream.status,
                        body=data,
                        headers=resp_headers,
                    )
        except Exception as exc:
            return web.json_response(
                {
                    "ok": False,
                    "error": f"Local app on 127.0.0.1:{port} is not reachable: {exc}",
                },
                status=502,
            )

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30.0)
        await ws.prepare(request)
        state.clients.add(ws)
        try:
            init_payload = state.build_init_payload()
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
    app.router.add_get("/api/providers", api_providers)
    app.router.add_post("/api/provider", api_switch_provider)
    app.router.add_get("/api/models", api_models)
    app.router.add_post("/api/model", api_set_model)
    app.router.add_get("/api/projects", api_projects)
    app.router.add_post("/api/project", api_set_project)
    app.router.add_get("/api/history", api_history)
    app.router.add_post("/api/send", api_send)
    app.router.add_get("/api/actions", api_actions)
    app.router.add_post("/api/action", api_click_action)
    app.router.add_get("/api/windows", api_list_windows)
    app.router.add_get("/api/live-frame", api_live_frame)
    app.router.add_post("/api/screenshot", api_capture_screenshot)
    app.router.add_get("/api/screenshots", api_list_screenshots)
    app.router.add_get("/api/screenshots/{filename}", api_get_screenshot)
    app.router.add_get("/api/reports", api_list_reports)
    app.router.add_post("/api/reports/generate", api_generate_report)
    app.router.add_get("/api/reports/{report_id}", api_get_report)
    app.router.add_get("/api/session-media/{filename}", api_get_session_media)
    app.router.add_get("/api/session-artifacts/{filename}", api_get_session_artifact)
    app.router.add_get("/api/preview/ports", api_preview_ports)
    app.router.add_route("*", "/preview/{port}", preview_proxy)
    app.router.add_route("*", "/preview/{port}/{tail:.*}", preview_proxy)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static", config.STATIC_DIR, show_index=False)
    return app


def main() -> None:
    setup_logging()
    config.assert_localhost_only()
    app = build_app()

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
