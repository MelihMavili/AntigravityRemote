"""Automatic startup security and health check for Antigravity Remote.

Checks performed before starting the web server:
  1. pip-audit -r requirements.txt (HARD FAIL on any CVE or audit error)
  2. Strict 127.0.0.1 bind host verification for server & CDP (HARD FAIL)
  3. CDP 127.0.0.1:9222 reachability and selectors.json match check (WARN)
  4. Tailscale daemon and `tailscale serve` active routing check (WARN)
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import cdp_injector
import config


def _find_tailscale_exe() -> str | None:
    found = shutil.which("tailscale")
    if found:
        return found
    candidates: list[Path] = []
    if sys.platform == "win32":
        candidates = [Path(r"C:\Program Files\Tailscale\tailscale.exe")]
    elif sys.platform == "darwin":
        candidates = [
            Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"),
            Path("/opt/homebrew/bin/tailscale"),
            Path("/usr/local/bin/tailscale"),
        ]
    else:
        candidates = [
            Path("/usr/bin/tailscale"),
            Path("/usr/local/bin/tailscale"),
        ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def check_pip_audit() -> bool:
    """Run pip-audit -r requirements.txt and abort if exit code is non-zero."""
    print("[1/4] Security audit (pip-audit -r requirements.txt)...")
    if not config.REQUIREMENTS_PATH.exists():
        print(f"  [FAIL] requirements.txt not found at {config.REQUIREMENTS_PATH}")
        return False

    cmd = [
        sys.executable,
        "-m",
        "pip_audit",
        "-r",
        str(config.REQUIREMENTS_PATH),
        "--no-deps",
        "--format",
        "json",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    except FileNotFoundError:
        print("  [FAIL] pip-audit is not installed in the virtual environment.")
        return False
    except subprocess.TimeoutExpired:
        print("  [FAIL] pip-audit timed out. Check network connectivity and retry.")
        return False

    if proc.returncode == 0:
        print("  [OK] No known vulnerabilities found in requirements.txt.")
        return True

    print(f"  [FAIL] pip-audit exited with code {proc.returncode}. Aborting startup!")
    parsed: Any = None
    try:
        parsed = json.loads(proc.stdout)
    except json.JSONDecodeError:
        pass

    if isinstance(parsed, dict) and isinstance(parsed.get("dependencies"), list):
        vulns_found = False
        for dep in parsed["dependencies"]:
            vulns = dep.get("vulns") or []
            if not vulns:
                continue
            vulns_found = True
            name = dep.get("name", "unknown")
            ver = dep.get("version", "?")
            for v in vulns:
                vid = v.get("id", "UNKNOWN")
                fixes = v.get("fix_versions") or []
                fix_str = ", ".join(fixes) if fixes else "no fix version listed"
                print(
                    f"    - Package '{name}=={ver}': {vid} -> update to: {fix_str}"
                )
        if not vulns_found and proc.stderr.strip():
            print(f"  [DETAIL] {proc.stderr.strip()}")
    else:
        if proc.stdout.strip():
            print(proc.stdout.strip())
        if proc.stderr.strip():
            print(proc.stderr.strip())
    return False


def check_localhost_binding() -> bool:
    """Verify server and CDP bind hosts are strictly 127.0.0.1."""
    print("[2/4] Strict localhost binding check...")
    try:
        config.assert_localhost_only()
    except RuntimeError as exc:
        print(f"  [FAIL] {exc}")
        return False

    print(
        f"  [OK] Server={config.SERVER_HOST}:{config.SERVER_PORT}, "
        f"CDP={config.CDP_HOST}:{config.CDP_PORT} (strict 127.0.0.1 only)"
    )
    return True


def check_cdp_and_selectors() -> None:
    """Check if CDP 127.0.0.1:9222 is reachable and selectors.json matches."""
    print("[3/4] CDP endpoint & selectors.json check...")
    health = asyncio.run(cdp_injector.check_cdp_health(timeout=3.0))
    if not health.get("reachable"):
        print(
            f"  [WARN] CDP is not reachable at http://{config.CDP_HOST}:{config.CDP_PORT}."
        )
        print(
            "         Prompt sending requires Antigravity IDE to be started with:"
        )
        print(
            "         --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1"
        )
        return

    matched_input = health.get("matched_input_selector")
    matched_submit = health.get("matched_submit_selector")
    target = health.get("matched_target") or {}
    if matched_input:
        print(
            f"  [OK] CDP reachable ({health.get('targets_count')} target(s)). "
            f"Matched input '{matched_input}' in {target.get('title')!r}."
        )
        if matched_submit:
            print(f"  [OK] Matched submit button '{matched_submit}'.")
        else:
            print(
                "  [INFO] No submit button matched; Enter key will be used to submit."
            )
    else:
        print(
            f"  [WARN] CDP is reachable ({health.get('targets_count')} target(s)), "
            "but selectors.json did not match any visible chat input."
        )
        inspect_cmd = (
            ".venv\\Scripts\\python.exe inspect_cdp.py"
            if sys.platform == "win32"
            else "./.venv/bin/python inspect_cdp.py"
        )
        print(f"         Run '{inspect_cmd}' to inspect and update selectors.json.")


def check_tailscale() -> None:
    """Check whether Tailscale is running and tailscale serve is active."""
    print("[4/4] Tailscale & tailscale serve check...")
    ts_exe = _find_tailscale_exe()
    if not ts_exe:
        print(
            "  [WARN] 'tailscale' CLI not found. Install Tailscale "
            "to access this panel privately from your phone."
        )
        return

    try:
        status_proc = subprocess.run(
            [ts_exe, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if status_proc.returncode != 0:
            print(
                f"  [WARN] Tailscale is not running or not logged in: "
                f"{status_proc.stderr.strip() or status_proc.stdout.strip()}"
            )
            return
        status_data = json.loads(status_proc.stdout)
        backend_state = status_data.get("BackendState", "Unknown")
        if backend_state != "Running":
            print(f"  [WARN] Tailscale BackendState is '{backend_state}' (expected 'Running').")
        else:
            dns_name = (status_data.get("Self") or {}).get("DNSName", "").rstrip(".")
            print(f"  [OK] Tailscale is Running ({dns_name or 'connected'}).")
    except Exception as exc:
        print(f"  [WARN] Could not query Tailscale status: {exc}")
        return

    try:
        serve_proc = subprocess.run(
            [ts_exe, "serve", "status"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        out = (serve_proc.stdout + "\n" + serve_proc.stderr).strip()
        expected = f"{config.SERVER_HOST}:{config.SERVER_PORT}"
        if serve_proc.returncode == 0 and expected in out:
            print(f"  [OK] tailscale serve is active and forwarding to http://{expected}.")
        else:
            print(
                f"  [WARN] tailscale serve is not forwarding to http://{expected}."
            )
            print(
                f"         Run: tailscale serve --bg http://{expected}"
            )
    except Exception as exc:
        print(f"  [WARN] Could not query 'tailscale serve status': {exc}")


def main() -> int:
    print("=== Antigravity Remote Preflight Security & Health Check ===")
    ok_audit = check_pip_audit()
    ok_bind = check_localhost_binding()
    if not (ok_audit and ok_bind):
        print("\n[ABORTED] Critical security check failed. Server will NOT start.")
        return 1

    check_cdp_and_selectors()
    check_tailscale()
    print("\n[PASS] Preflight checks complete. Safe to start server.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
