# Antigravity Remote

> **Language:** English | [Türkçe](README.tr.md)

Lightweight, security-first, self-hosted remote monitoring and control web panel for Antigravity IDE on Windows 11, accessed exclusively over your private Tailscale network (`tailscale serve`).

## Security Model

- **Zero third-party messaging platforms** (no Telegram, no external relays).
- **Strict localhost binding only:** both the web server (`127.0.0.1:8765`) and Antigravity IDE CDP (`127.0.0.1:9222`) bind strictly to `127.0.0.1`.
- **Automatic startup CVE audit:** `preflight.py` runs `pip-audit -r requirements.txt` and aborts startup if any known vulnerability is detected.
- **Private tailnet access only:** exposed via `tailscale serve --bg http://127.0.0.1:8765` (never public internet).

## Quick Setup (Windows 11)

1. **Create virtual environment and install pinned dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m pip install pip-audit
   ```

2. **Create your local `.bat` launchers from the anonymized templates:**
   - Copy `Antigravity_Remote_Baslat.example.bat` to `Antigravity_Remote_Baslat.bat`
   - Copy `Antigravity_Remote_Durdur.example.bat` to `Antigravity_Remote_Durdur.bat`
   - In both `.bat` files, replace `YOUR_PROJECT_DIR_HERE` with the full path to your `AntigravityRemote` folder (for example, `C:\Users\YourName\Projects\AntigravityRemote`).
   - Optionally copy both `.bat` files to your Desktop for one-click access.

3. **Set up Tailscale:**
   - Install Tailscale on Windows and your phone, signed into the same private tailnet.
   - Enable **MagicDNS** and **HTTPS Certificates** in the Tailscale Admin Console.
   - Run:
     ```powershell
     tailscale serve --bg http://127.0.0.1:8765
     tailscale serve status
     ```

4. **Launch & verify CDP selectors:**
   - Close any existing Antigravity IDE window and double-click `Antigravity_Remote_Baslat.bat`.
   - Verify DOM selectors against your live IDE:
     ```powershell
     .\.venv\Scripts\python.exe inspect_cdp.py
     .\.venv\Scripts\python.exe preflight.py
     ```

5. **Open on your phone:**
   - Visit `https://<your-device>.<your-tailnet>.ts.net/` while connected to Tailscale.
   - Use **Add to Home Screen** in Chrome to install as a dark-mode PWA.
