"""Screenshot archive, session artifact renderer, and clean visual report generator.

All outputs are stored locally under reports/ (gitignored) or read safely from
the active Antigravity session's brain directory, and served only over
127.0.0.1:8765 (private Tailscale Serve). Zero external dependencies.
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
_SAFE_MEDIA_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(png|jpg|jpeg|webp|svg)$", re.IGNORECASE)
_SAFE_ARTIFACT_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(md|html)$", re.IGNORECASE)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
REPORT_EXTENSIONS = {".md", ".html"}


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


def resolve_conversation_dir(conversation_id: str | None) -> Path | None:
    """Locate the active conversation's brain directory."""
    if not conversation_id or "/" in conversation_id or "\\" in conversation_id or ".." in conversation_id:
        return None
    for root in config.BRAIN_DIRS:
        candidate = root / conversation_id
        if candidate.is_dir():
            return candidate
    return None


def get_session_media_path(conversation_id: str | None, filename: str) -> Path | None:
    """Safely resolve an image file inside the active conversation's brain dir."""
    if not _SAFE_MEDIA_RE.match(filename):
        return None
    conv_dir = resolve_conversation_dir(conversation_id)
    if conv_dir is None:
        return None
    candidate = (conv_dir / filename).resolve()
    try:
        candidate.relative_to(conv_dir.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def get_session_artifact_path(conversation_id: str | None, filename: str) -> Path | None:
    """Safely resolve a .md or .html artifact inside the active conversation's brain dir."""
    if not _SAFE_ARTIFACT_RE.match(filename):
        return None
    conv_dir = resolve_conversation_dir(conversation_id)
    if conv_dir is None:
        return None
    candidate = (conv_dir / filename).resolve()
    try:
        candidate.relative_to(conv_dir.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def list_session_artifacts(conversation_id: str | None) -> list[dict[str, Any]]:
    """List .md / .html report artifacts created in the active session directory."""
    conv_dir = resolve_conversation_dir(conversation_id)
    if conv_dir is None:
        return []
    items: list[dict[str, Any]] = []
    for p in sorted(conv_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() not in REPORT_EXTENSIONS:
            continue
        if not _SAFE_ARTIFACT_RE.match(p.name):
            continue
        mtime = datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
        items.append(
            {
                "id": f"session:{p.name}",
                "title": p.stem.replace("_", " ").replace("-", " ").title(),
                "filename": p.name,
                "created_at": mtime,
                "status": "ARTIFACT",
                "screenshot_count": 0,
                "url": f"/api/session-artifacts/{p.name}",
                "download_url": f"/api/session-artifacts/{p.name}?download=1",
                "kind": "session_artifact",
            }
        )
    return items


def render_markdown_to_html_page(md_text: str, title: str, conv_dir: Path | None = None) -> str:
    """Convert a Markdown artifact into a clean, mobile-friendly dark HTML page."""
    lines = md_text.splitlines()
    body_parts: list[str] = []
    in_code = False
    code_buf: list[str] = []
    in_list = False

    def flush_list() -> None:
        nonlocal in_list
        if in_list:
            body_parts.append("</ul>")
            in_list = False

    def format_inline(text: str) -> str:
        # Embed local image syntax ![alt](path) if pointing to a sibling image
        def _img_sub(match: re.Match[str]) -> str:
            alt = html.escape(match.group(1))
            src = match.group(2).strip()
            name = Path(src).name
            if conv_dir is not None and _SAFE_MEDIA_RE.match(name):
                img_path = conv_dir / name
                if img_path.is_file():
                    mime = "image/svg+xml" if img_path.suffix.lower() == ".svg" else (
                        "image/jpeg" if img_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
                    )
                    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                    return f'<figure class="shot"><img src="data:{mime};base64,{b64}" alt="{alt}" /><figcaption>{alt or html.escape(name)}</figcaption></figure>'
            return f"<em>[{alt or 'image'}]</em>"

        escaped = html.escape(text)
        # Restore markdown images using original text before escaping? Easier: match on raw text carefully
        parts: list[str] = []
        last = 0
        for m in re.finditer(r"!\[([^\]]*)\]\(([^)]+)\)", text):
            parts.append(html.escape(text[last : m.start()]))
            parts.append(_img_sub(m))
            last = m.end()
        if parts:
            parts.append(html.escape(text[last:]))
            escaped = "".join(parts)

        escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
        return escaped

    for raw in lines:
        if raw.strip().startswith("```"):
            flush_list()
            if in_code:
                body_parts.append(f'<pre class="code">{html.escape(chr(10).join(code_buf))}</pre>')
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(raw)
            continue

        stripped = raw.strip()
        if not stripped:
            flush_list()
            continue
        if stripped.startswith("### "):
            flush_list()
            body_parts.append(f"<h3>{format_inline(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            flush_list()
            body_parts.append(f"<h2>{format_inline(stripped[3:])}</h2>")
        elif stripped.startswith("# "):
            flush_list()
            body_parts.append(f"<h1>{format_inline(stripped[2:])}</h1>")
        elif stripped.startswith(("- ", "* ")):
            if not in_list:
                body_parts.append("<ul>")
                in_list = True
            body_parts.append(f"<li>{format_inline(stripped[2:])}</li>")
        else:
            flush_list()
            body_parts.append(f"<p>{format_inline(stripped)}</p>")

    flush_list()
    if in_code and code_buf:
        body_parts.append(f'<pre class="code">{html.escape(chr(10).join(code_buf))}</pre>')

    return _wrap_report_html(title=title, body_html="\n".join(body_parts))


def _wrap_report_html(*, title: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(title)}</title>
  <style>
    body {{ margin: 0; padding: 16px; background: #0b0f17; color: #e6edf7; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; line-height: 1.55; }}
    .wrap {{ max-width: 780px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }}
    .card {{ background: #121826; border: 1px solid #253047; border-radius: 14px; padding: 16px; }}
    h1 {{ margin: 0 0 8px; font-size: 20px; color: #38bdf8; }}
    h2 {{ margin: 14px 0 8px; font-size: 15px; color: #93c5fd; }}
    h3 {{ margin: 10px 0 6px; font-size: 14px; color: #cbd5e1; }}
    p {{ margin: 0 0 10px; font-size: 14px; color: #dbe5f3; }}
    ul {{ margin: 0 0 10px; padding-left: 20px; font-size: 14px; }}
    li {{ margin-bottom: 5px; }}
    code {{ background: #182133; padding: 2px 6px; border-radius: 5px; font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: #7dd3fc; }}
    pre.code {{ background: #0e1420; border: 1px solid #253047; border-radius: 10px; padding: 12px; overflow-x: auto; font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: #cbd5e1; white-space: pre-wrap; }}
    .meta-row {{ display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; color: #9fb0c9; }}
    .pill {{ background: #182133; border: 1px solid #253047; border-radius: 999px; padding: 3px 10px; }}
    .steps {{ display: flex; flex-direction: column; gap: 14px; }}
    .shot {{ margin: 0; background: #0e1420; border: 1px solid #253047; border-radius: 12px; overflow: hidden; }}
    .shot img {{ width: 100%; height: auto; display: block; }}
    .shot figcaption {{ padding: 9px 12px; font-size: 12px; color: #9fb0c9; }}
    details {{ background: #0f1522; border: 1px solid #253047; border-radius: 10px; padding: 10px 12px; }}
    summary {{ cursor: pointer; font-size: 13px; font-weight: 600; color: #93c5fd; }}
    .muted {{ color: #8b9bb4; font-size: 13px; }}
  </style>
</head>
<body>
  <div class="wrap">
    {body_html}
  </div>
</body>
</html>
"""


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
    max_screenshots: int = 8,
) -> dict[str, Any]:
    """Build a clean, concise dark-mode visual report with step-by-step screenshots."""
    ensure_dirs()
    now = datetime.now()
    ts_id = now.strftime("%Y%m%d_%H%M%S")
    report_id = f"report_{ts_id}"
    report_title = title.strip() or f"Visual Report - {now.strftime('%d.%m.%Y %H:%M')}"

    conv_id = str(watcher_snapshot.get("conversation_id") or "")
    conv_dir = resolve_conversation_dir(conv_id)

    # Collect screenshots in chronological order (Step 1 -> Step N)
    selected_paths: list[Path] = []
    if screenshot_filenames:
        for fn in screenshot_filenames:
            p = get_screenshot_path(fn) or get_session_media_path(conv_id, fn)
            if p is not None:
                selected_paths.append(p)
    else:
        candidates: list[Path] = []
        for meta in list_screenshots(limit=max_screenshots):
            p = get_screenshot_path(meta["filename"])
            if p is not None:
                candidates.append(p)
        if conv_dir is not None:
            for p in conv_dir.iterdir():
                if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTENSIONS:
                    candidates.append(p)
        candidates.sort(key=lambda p: p.stat().st_mtime)
        selected_paths = candidates[-max_screenshots:]

    agent_status = str(watcher_snapshot.get("status") or "IDLE")
    messages = list(watcher_snapshot.get("messages") or [])

    # Extract only the latest assistant summary (and any error) — no noisy log dump
    latest_summary = ""
    latest_error = ""
    for m in reversed(messages):
        mtype = m.get("type")
        txt = str(m.get("text") or "").strip()
        if mtype == "ERROR_MESSAGE" and not latest_error and txt:
            latest_error = txt
        if mtype == "PLANNER_RESPONSE" and not latest_summary and txt and not txt.startswith("[Running tools:"):
            latest_summary = txt
        if latest_summary and latest_error:
            break

    git_status = _run_git_snippet(["status", "--short"])
    changed_count = len([l for l in git_status.splitlines() if l.strip()]) if git_status else 0

    shots_html_parts: list[str] = []
    for idx, p in enumerate(selected_paths, 1):
        mime = "image/svg+xml" if p.suffix.lower() == ".svg" else (
            "image/jpeg" if p.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
        )
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%H:%M:%S")
        shots_html_parts.append(
            f"""
            <figure class="shot">
              <img src="data:{mime};base64,{b64}" alt="Step {idx}" loading="lazy" />
              <figcaption><strong>Step {idx}</strong> &middot; {html.escape(p.name)} &middot; {mtime}</figcaption>
            </figure>
            """
        )

    shots_block = (
        f'<div class="steps">{"".join(shots_html_parts)}</div>'
        if shots_html_parts
        else '<p class="muted">No screenshots captured yet.</p>'
    )

    summary_block = ""
    if latest_summary:
        summary_block = f"""
        <section class="card">
          <h2>Summary</h2>
          <p style="white-space: pre-wrap;">{html.escape(latest_summary)}</p>
        </section>
        """

    error_block = ""
    if latest_error:
        error_block = f"""
        <section class="card" style="border-color:#7f1d1d;background:#2b141a;">
          <h2 style="color:#fca5a5;">Error</h2>
          <p style="white-space: pre-wrap;">{html.escape(latest_error)}</p>
        </section>
        """

    details_block = ""
    if git_status:
        details_block = f"""
        <details>
          <summary>Changed Files ({changed_count})</summary>
          <pre class="code" style="margin-top:10px;">{html.escape(git_status)}</pre>
        </details>
        """

    body_html = f"""
    <header class="card">
      <h1>{html.escape(report_title)}</h1>
      <div class="meta-row">
        <span class="pill">{html.escape(now.strftime("%d.%m.%Y %H:%M"))}</span>
        <span class="pill">Status: {html.escape(agent_status)}</span>
        <span class="pill">{len(selected_paths)} visual(s)</span>
        <span class="pill">{changed_count} file(s) changed</span>
      </div>
    </header>
    <section class="card">
      <h2>Visual Walkthrough</h2>
      {shots_block}
    </section>
    {error_block}
    {summary_block}
    {details_block}
    """

    html_doc = _wrap_report_html(title=report_title, body_html=body_html)
    html_path = config.REPORTS_DIR / f"{report_id}.html"
    meta_path = config.REPORTS_DIR / f"{report_id}.json"
    html_path.write_text(html_doc, encoding="utf-8")

    meta = {
        "id": report_id,
        "title": report_title,
        "created_at": now.isoformat(timespec="seconds"),
        "conversation_id": conv_id or "N/A",
        "status": agent_status,
        "screenshot_count": len(selected_paths),
        "screenshots": [p.name for p in selected_paths],
        "url": f"/api/reports/{report_id}",
        "download_url": f"/api/reports/{report_id}?download=1",
        "kind": "visual_report",
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def list_reports(conversation_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    """Return both generated visual reports and session markdown/HTML artifacts."""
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

    if conversation_id:
        items.extend(list_session_artifacts(conversation_id))

    items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return items[:limit]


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
