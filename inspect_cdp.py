"""Interactive CDP DOM inspector for Antigravity IDE.

Run this script while Antigravity IDE is open with:
    --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1

It lists all debuggable targets, tests selectors.json, and discovers
candidate chat input and submit button selectors in the live DOM.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

import aiohttp

import cdp_injector
import config

DISCOVERY_JS = """
(() => {
  function collectDocs(rootDoc) {
    const docs = [{ doc: rootDoc, frame: 'top' }];
    const queue = [rootDoc];
    let idx = 0;
    while (queue.length > 0) {
      const d = queue.shift();
      let frames = [];
      try { frames = Array.from(d.querySelectorAll('iframe')); } catch (e) {}
      for (const f of frames) {
        try {
          if (f.contentDocument && !docs.some(x => x.doc === f.contentDocument)) {
            idx += 1;
            docs.push({ doc: f.contentDocument, frame: `iframe#${idx}:${f.src || f.id || ''}` });
            queue.push(f.contentDocument);
          }
        } catch (e) {}
      }
    }
    return docs;
  }

  function isVisible(el) {
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = el.ownerDocument.defaultView.getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  }

  function describe(el, frame) {
    const rect = el.getBoundingClientRect();
    return {
      frame,
      tag: el.tagName.toLowerCase(),
      id: el.id || null,
      classes: (typeof el.className === 'string' ? el.className : '').trim().slice(0, 120) || null,
      role: el.getAttribute('role'),
      contenteditable: el.getAttribute('contenteditable'),
      ariaLabel: el.getAttribute('aria-label'),
      placeholder: el.getAttribute('placeholder') || el.getAttribute('data-placeholder'),
      title: el.getAttribute('title'),
      dataTestId: el.getAttribute('data-testid'),
      type: el.getAttribute('type'),
      rect: { x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height) },
      text: (el.innerText || '').trim().slice(0, 40) || null
    };
  }

  const inputs = [];
  const buttons = [];
  for (const { doc, frame } of collectDocs(document)) {
    const inputEls = doc.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]');
    for (const el of inputEls) {
      if (isVisible(el)) inputs.push(describe(el, frame));
    }
    const btnEls = doc.querySelectorAll('button, [role="button"]');
    for (const el of btnEls) {
      if (!isVisible(el)) continue;
      const meta = (
        (el.getAttribute('aria-label') || '') + ' ' +
        (el.getAttribute('title') || '') + ' ' +
        (el.getAttribute('data-testid') || '') + ' ' +
        (el.innerText || '')
      ).toLowerCase();
      if (meta.includes('send') || meta.includes('submit') || el.getAttribute('type') === 'submit') {
        buttons.push(describe(el, frame));
      }
    }
  }
  return { inputs, buttons };
})()
"""


async def inspect_live(mark_verified: bool = False) -> int:
    config.assert_localhost_only()
    print(f"Checking CDP endpoint at http://{config.CDP_HOST}:{config.CDP_PORT} ...")
    targets = await cdp_injector.list_cdp_targets(timeout=4.0)
    if not targets:
        print(
            "[ERROR] CDP endpoint is not reachable.\n"
            "Make sure Antigravity IDE was launched with:\n"
            '  --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1'
        )
        return 1

    print(f"\nFound {len(targets)} CDP target(s):")
    for idx, t in enumerate(targets, 1):
        print(f"  {idx}. [{t.get('type')}] {t.get('title')!r} | {t.get('url')}")

    print("\n--- Testing current selectors.json ---")
    health = await cdp_injector.check_cdp_health(timeout=4.0)
    if health.get("matched_input_selector"):
        mt = health["matched_target"]
        print(f"[OK] Matched target: {mt.get('title')!r}")
        print(f"[OK] Matched chat_input:    {health.get('matched_input_selector')}")
        print(f"[OK] Matched input kind:    {health.get('matched_input_kind')}")
        print(
            f"[OK] Matched submit_button: {health.get('matched_submit_selector') or '(none - will use Enter)'}"
        )
        if mark_verified:
            data = cdp_injector.load_selectors()
            data["verified"] = True
            config.SELECTORS_PATH.write_text(
                json.dumps(data, indent=2) + "\n", encoding="utf-8"
            )
            print("[OK] Marked selectors.json as verified=true.")
        actions = await cdp_injector.get_pending_actions(timeout=3.0)
        if actions:
            print(f"[INFO] Visible approval/action buttons ({len(actions)}):")
            for a in actions:
                print(f"  - [{a.get('kind')}] {a.get('label')!r} | context={a.get('context', '')[:80]!r}")
        else:
            print("[INFO] No pending approval buttons currently visible.")
    else:
        print(f"[WARN] {health.get('error')}")

    print("\n--- Live DOM Candidate Discovery ---")
    client_timeout = aiohttp.ClientTimeout(total=8.0)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        for t in targets:
            ws_url = str(t.get("webSocketDebuggerUrl") or "")
            if not ws_url or "devtools://" in str(t.get("url") or ""):
                continue
            try:
                async with session.ws_connect(ws_url) as ws:
                    cdp = cdp_injector.CDPClient(ws)
                    res: Any = await cdp.evaluate(DISCOVERY_JS, timeout=5.0)
                    if not isinstance(res, dict):
                        continue
                    inputs = res.get("inputs") or []
                    buttons = res.get("buttons") or []
                    if not inputs and not buttons:
                        continue
                    print(f"\nTarget: {t.get('title')!r} ({t.get('url')})")
                    if inputs:
                        print("  Visible editable inputs:")
                        for item in inputs:
                            print("   ", json.dumps(item, ensure_ascii=False))
                    if buttons:
                        print("  Visible send/submit buttons:")
                        for item in buttons:
                            print("   ", json.dumps(item, ensure_ascii=False))
            except Exception as exc:
                print(f"  [skip] {t.get('title')!r}: {exc}")

    return 0 if health.get("matched_input_selector") else 2


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect Antigravity IDE CDP targets and verify selectors.json."
    )
    parser.add_argument(
        "--mark-verified",
        action="store_true",
        help="Set verified=true in selectors.json if a chat_input selector matches.",
    )
    args = parser.parse_args()
    return asyncio.run(inspect_live(mark_verified=args.mark_verified))


if __name__ == "__main__":
    sys.exit(main())
