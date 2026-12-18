"""Screenshot archive, session artifact browser, and visual HTML report generator.

All outputs are stored locally under reports/ (gitignored) and served only
over 127.0.0.1:8765 (private Tailscale Serve). Zero external dependencies.
"""

from __future__ import annotations

import base64
import html
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import config

_SAFE_PNG_RE = re.compile(r"^[A-Za-z0-9_.-]+\.png$")
_SAFE_REPORT_RE = re.compile(r"^report_[0-9_]+$")


def ensure_dirs() -> None:
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    config.SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)


def save_screenshot(png_bytes: bytes, scope: str = "ide") -> dict[str, Any]:
    """Persist a captured PNG screenshot and return its metadata."""
    ensure_dirs()
    safe_scope = re.sub(r"[^a-zA-Z0-9_-]", "", scope or "ide") or "ide"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
    filename = f"shot_{ts}_{safe_scope}.png"
    path = config.SCREENSHOTS_DIR / filename
    path.write_bytes(png_bytes)
    return _screenshot_meta(path)


def _screenshot_meta(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "filename": path.name,
        "created_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "size_bytes": stat.st_size,
        "url": f"/api/screenshots/{path.name}",
    }


def list_screenshots(limit: int = 30) -> list[dict[str, Any]]:
    """Return saved screenshots ordered newest first."""
    ensure_dirs()
    files = sorted(
        (p for p in config.SCREENSHOTS_DIR.glob("*.png") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [_screenshot_meta(p) for p in files[:limit]]


def get_screenshot_path(filename: str) -> Path | None:
    """Safely resolve a screenshot filename inside SCREENSHOTS_DIR."""
    if not _SAFE_PNG_RE.match(filename):
        return None
    candidate = (config.SCREENSHOTS_DIR / filename).resolve()
    try:
        candidate.relative_to(config.SCREENSHOTS_DIR.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _run_git_snippet(args: list[str]) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(config.PROJECT_DIR),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return ""


def generate_visual_report(
    watcher_snapshot: dict[str, Any],
    *,
    title: str = "",
    screenshot_filenames: list[str] | None = None,
    max_screenshots: int = 6,
) -> dict[str, Any]:
    """Build a self-contained dark-mode HTML report with embedded PNG screenshots."""
    ensure_dirs()
    now = datetime.now()
    ts_id = now.strftime("%Y%m%d_%H%M%S")
    report_id = f"report_{ts_id}"
    report_title = title.strip() or f"Antigravity Report - {now.strftime('%Y-%m-%d %H:%M')}"

    # Collect screenshots to embed
    selected_paths: list[Path] = []
    if screenshot_filenames:
        for fn in screenshot_filenames:
            p = get_screenshot_path(fn)
            if p is not None:
                selected_paths.append(p)
    else:
        for meta in list_screenshots(limit=max_screenshots):
            p = get_screenshot_path(meta["filename"])
            if p is not None:
                selected_paths.append(p)

    conv_id = str(watcher_snapshot.get("conversation_id") or "N/A")
    agent_status = str(watcher_snapshot.get("status") or "IDLE")
    messages = list(watcher_snapshot.get("messages") or [])[-20:]
    git_status = _run_git_snippet(["status", "--short"])
    git_diff = _run_git_snippet(["diff", "--stat"])

    shots_html_parts: list[str] = []
    for p in selected_paths:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        shots_html_parts.append(
            f"""
            <figure class="shot">
              <img src="data:image/png;base64,{b64}" alt="{html.escape(p.name)}" loading="lazy" />
              <figcaption>{html.escape(p.name)} &middot; {html.escape(mtime)}</figcaption>
            </figure>
            """
        )

    shots_section = (
        "\n".join(shots_html_parts)
        if shots_html_parts
        else '<p class="muted">No screenshots attached to this report.</p>'
    )

    msg_html_parts: list[str] = []
    for m in messages:
        role = html.escape(str(m.get("type") or "MESSAGE"))
        created = html.escape(str(m.get("created_at") or ""))
        text = html.escape(str(m.get("text") or ""))
        tools = m.get("tools") or []
        tools_html = ""
        if tools:
            chips = "".join(
                f'<span class="chip">{html.escape(str(t))}</span>' for t in tools
            )
            tools_html = f'<div class="chips">{chips}</div>'
        cls = (
            "msg-user"
            if role == "USER_INPUT"
            else ("msg-err" if role == "ERROR_MESSAGE" else "msg-ai")
        )
        msg_html_parts.append(
            f"""
            <article class="msg {cls}">
              <div class="meta"><strong>{role}</strong><span>{created}</span></div>
              <pre>{text}</pre>
              {tools_html}
            </article>
            """
        )

    msgs_section = (
        "\n".join(msg_html_parts)
        if msg_html_parts
        else '<p class="muted">No recent conversation messages recorded.</p>'
    )

    git_block = ""
    if git_status or git_diff:
        git_text = "\n".join(part for part in (git_status, git_diff) if part)
        git_block = f"""
        <section class="card">
          <h2>Workspace Changes (git)</h2>
          <pre class="code">{html.escape(git_text)}</pre>
        </section>
        """

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(report_title)}</title>
  <style>
    body {{ margin: 0; padding: 18px; background: #0b0f17; color: #e6edf7; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; line-height: 1.5; }}
    .wrap {{ max-width: 920px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
    .card {{ background: #121826; border: 1px solid #253047; border-radius: 14px; padding: 16px; }}
    h1 {{ margin: 0 0 8px; font-size: 20px; color: #38bdf8; }}
    h2 {{ margin: 0 0 12px; font-size: 15px; color: #93c5fd; text-transform: uppercase; letter-spacing: 0.04em; }}
    .summary {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 13px; color: #9fb0c9; }}
    .pill {{ background: #182133; border: 1px solid #253047; border-radius: 999px; padding: 4px 10px; }}
    .shots {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }}
    .shot {{ margin: 0; background: #0e1420; border: 1px solid #253047; border-radius: 10px; overflow: hidden; }}
    .shot img {{ width: 100%; height: auto; display: block; }}
    .shot figcaption {{ padding: 8px 10px; font-size: 11px; color: #8b9bb4; font-family: ui-monospace, Consolas, monospace; }}
    .msg {{ border: 1px solid #253047; border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; background: #0f1522; }}
    .msg-user {{ border-color: #25557d; background: #13283d; }}
    .msg-err {{ border-color: #7f1d1d; background: #2b141a; }}
    .meta {{ display: flex; justify-content: space-between; font-size: 11px; color: #8b9bb4; margin-bottom: 6px; }}
    pre {{ margin: 0; white-space: pre-wrap; word-break: break-word; font-family: inherit; font-size: 13px; }}
    pre.code {{ font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: #cbd5e1; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; }}
    .chip {{ font-size: 11px; font-family: ui-monospace, Consolas, monospace; background: #182133; border: 1px solid #253047; border-radius: 6px; padding: 2px 6px; color: #94a3b8; }}
    .muted {{ color: #8b9bb4; font-size: 13px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="card">
      <h1>{html.escape(report_title)}</h1>
      <div class="summary">
        <span class="pill">Generated: {html.escape(now.strftime("%Y-%m-%d %H:%M:%S"))}</span>
        <span class="pill">Status: {html.escape(agent_status)}</span>
        <span class="pill">Session: {html.escape(conv_id[:8])}</span>
        <span class="pill">Screenshots: {len(selected_paths)}</span>
      </div>
    </header>
    <section class="card">
      <h2>Visual Captures</h2>
      <div class="shots">{shots_section}</div>
    </section>
    {git_block}
    <section class="card">
      <h2>Recent Activity</h2>
      {msgs_section}
    </section>
  </div>
</body>
</html>
"""

    html_path = config.REPORTS_DIR / f"{report_id}.html"
    meta_path = config.REPORTS_DIR / f"{report_id}.json"
    html_path.write_text(html_doc, encoding="utf-8")

    meta = {
        "id": report_id,
        "title": report_title,
        "created_at": now.isoformat(timespec="seconds"),
        "conversation_id": conv_id,
        "status": agent_status,
        "screenshot_count": len(selected_paths),
        "screenshots": [p.name for p in selected_paths],
        "url": f"/api/reports/{report_id}",
        "download_url": f"/api/reports/{report_id}?download=1",
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def list_reports(limit: int = 30) -> list[dict[str, Any]]:
    """Return saved visual reports ordered newest first."""
    ensure_dirs()
    items: list[dict[str, Any]] = []
    meta_files = sorted(
        config.REPORTS_DIR.glob("report_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for mp in meta_files[:limit]:
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id"):
                items.append(data)
        except Exception:
            continue
    return items


def get_report_path(report_id: str) -> Path | None:
    """Safely resolve a report HTML file inside REPORTS_DIR."""
    if not _SAFE_REPORT_RE.match(report_id):
        return None
    candidate = (config.REPORTS_DIR / f"{report_id}.html").resolve()
    try:
        candidate.relative_to(config.REPORTS_DIR.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None
