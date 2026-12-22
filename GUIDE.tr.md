# Kullanım Kılavuzu (Adım Adım)

> **Dil:** [English Guide](GUIDE.md) | Türkçe Kılavuz | [README](README.tr.md)

Bu kılavuz; Windows 11, Ubuntu/Linux ve macOS üzerinde **Antigravity Remote** panelini sıfırdan kurup **Antigravity IDE, OpenCode, Claude Code, Codex CLI ve ChatGPT** ile telefonunuzdan güvenle kullanmanız için hazırlanmıştır.

---

## 1. Tailscale Kurulumu (Özel Ağ)

Tüm uzak erişim yalnızca size ait özel Tailscale ağı (`tailscale serve`) üzerinden yapılır; genel internete hiçbir port açılmaz.

1. Hem bilgisayarınıza hem de telefonunuza **Tailscale** kurun ve **aynı hesapla** giriş yapın.
   - **Windows / macOS:** https://tailscale.com/download
   - **Ubuntu / Linux:**
     ```bash
     curl -fsSL https://tailscale.com/install.sh | sh
     sudo tailscale up
     ```
2. Tailscale yönetim panelinde (**Admin Console → DNS**) şu iki ayarı açın:
   - **MagicDNS** → Açık
   - **HTTPS Certificates** → Açık
3. Bilgisayarda yerel paneli Tailscale'e bağlayın:
   - **Windows PowerShell:**
     ```powershell
     tailscale serve --bg http://127.0.0.1:8765
     tailscale serve status
     ```
   - **Ubuntu / Linux / macOS:**
     ```bash
     sudo tailscale serve --bg http://127.0.0.1:8765
     tailscale serve status
     ```
   Çıktıda cihazınıza özel adres görünecektir: `https://<cihaz-adiniz>.<tailnet>.ts.net/`  
   *(Aynı hesapta birden fazla bilgisayarınız veya sanal makineniz varsa her birinin kendi cihaz adına göre ayrı adresi olur ve hiç çakışmaz.)*

---

## 2. Projeyi Kurma

### Windows 11
```powershell
git clone https://github.com/MelihMavili/AntigravityRemote.git
cd AntigravityRemote
```
Ardından **`install.bat`** dosyasına çift tıklayın. Kurulum sihirbazı `.venv`, sabitlenmiş paketler, `pip-audit`, yerel başlatıcılar ve isteğe bağlı Masaüstü kısayollarını otomatik oluşturur.

### Ubuntu / Linux / macOS
```bash
sudo apt update && sudo apt install -y git python3-venv   # Ubuntu/Debian için
git clone https://github.com/MelihMavili/AntigravityRemote.git
cd AntigravityRemote
chmod +x install.sh start.sh stop.sh
./install.sh
```

---

## 3. Ajanlara Göre Başlatma Rehberi

### A) Antigravity IDE
- **Windows:** Açık Antigravity IDE varsa kapatıp **`Antigravity_Remote_Baslat.bat`** dosyasına çift tıklayın.
- **Linux / macOS:** `./start.sh` çalıştırın.
- Seçici doğrulaması gerekirse: `.\.venv\Scripts\python.exe inspect_cdp.py` (Linux/macOS: `./.venv/bin/python inspect_cdp.py`).

### B) OpenCode (v2 / v1)
1. Bir terminalde OpenCode'u yalnızca yerel adresle başlatın:
   ```bash
   opencode serve --hostname 127.0.0.1 --port 4096
   ```
   *(İsterseniz sabit şifre verebilirsiniz: `OPENCODE_SERVER_PASSWORD="sifreniz" opencode serve --hostname 127.0.0.1 --port 4096`)*
2. OpenCode terminalde bir şifre gösterdiyse, Remote sunucusunu o şifreyle başlatın:
   - **Linux / macOS:**
     ```bash
     ./stop.sh
     OPENCODE_SERVER_PASSWORD="OPENCODE_SIFRESI" REMOTE_DEFAULT_PROVIDER=opencode ./start.sh
     ```
   - **Windows PowerShell:**
     ```powershell
     $env:OPENCODE_SERVER_PASSWORD="OPENCODE_SIFRESI"
     $env:REMOTE_DEFAULT_PROVIDER="opencode"
     .\Antigravity_Remote_Baslat.bat
     ```
3. Telefondan **☰ → Active Agent → OpenCode (127.0.0.1)** seçin; üstte yeşil **`OC OK`** görünmelidir.

### C) Claude Code (CLI)
1. Kurulum ve 1 kerelik giriş:
   ```bash
   npm install -g @anthropic-ai/claude-code
   claude
   ```
2. Paneli başlatıp telefondan **☰ → Active Agent → Claude Code (CLI)** seçin.
   *(Çalışma klasörünü değiştirmek için `AGENT_WORKDIR=/proje/yolu` verebilirsiniz.)*

### D) OpenAI Codex (CLI)
1. Kurulum ve 1 kerelik giriş:
   ```bash
   npm install -g @openai/codex
   codex login
   ```
2. Paneli başlatıp telefondan **☰ → Active Agent → Codex (CLI)** seçin.

### E) ChatGPT (Tarayıcı CDP — API Anahtarsız)
1. Chrome veya Edge'i yerel CDP bayrağıyla açıp `chatgpt.com` sekmesinde oturum açın:
   ```bash
   chrome --remote-debugging-port=9223 --remote-debugging-address=127.0.0.1
   ```
2. Telefondan **☰ → Active Agent → ChatGPT (Browser CDP)** seçin.

---

## 4. Sorun Giderme

- **Telefonda `HTTP 502 Bad Gateway`:** Tailscale bağlantısı çalışıyor ama `127.0.0.1:8765` sunucusu henüz başlatılmamış. `./start.sh` veya `Antigravity_Remote_Baslat.bat` çalıştırın; hata varsa `logs/app.log` dosyasına bakın.
- **`OC OFF` uyarısı:** OpenCode'un çalıştığını ve şifre kullanıyorsa `OPENCODE_SERVER_PASSWORD` değişkeninin doğru verildiğini kontrol edin. Durumu görmek için: `curl -s http://127.0.0.1:8765/api/status`.
- **Ekran Kilitliyken (`Win+L`):** Canlı sohbet, mesaj gönderme, onay butonları, OpenCode, Claude Code, Codex ve IDE CDP yakalaması çalışmaya devam eder. Yalnızca Windows harici masaüstü/pencere yakalaması (Tkinter/PyQt) ekran kilidinin açık olmasını gerektirir. Bilgisayar **Uyku (Sleep)** moduna geçerse ağ kesilir; uzun işlerde Windows güç ayarlarından *Uyku → Hiçbir zaman* yapmanız önerilir.
