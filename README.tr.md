# Antigravity Remote

> **Dil:** [English](README.md) | Türkçe | **Detaylı Kılavuz:** [GUIDE.tr.md](GUIDE.tr.md) | [GUIDE.md](GUIDE.md)

**Windows 11, macOS ve Linux** üzerindeki Antigravity IDE'yi yalnızca kendi özel Tailscale ağınız (`tailscale serve`) üzerinden telefonunuzdan izlemenizi ve kontrol etmenizi sağlayan hafif, güvenlik odaklı, kendi sunucunuzda çalışan (self-hosted) web paneli.

## Özellikler

- **Canlı Konuşma İzleme:** Antigravity IDE'nin yerel kayıt dosyalarını (`transcript_full.jsonl` / `transcript.jsonl`) izler; eski mesajları yeni bildirim olarak tekrarlamadan `USER_INPUT`, `PLANNER_RESPONSE`, `ERROR_MESSAGE` ve `IDLE / RUNNING / ERROR` durumlarını canlı aktarır.
- **Yerel CDP ile Mesaj Gönderme ve Uzaktan Onay Butonları:** Yalnızca `127.0.0.1:9222` üzerindeki Chrome DevTools Protocol üzerinden sohbet kutusuna istem gönderir ve IDE'de çıkan onay butonlarını (`Run`, `Allow`, `Accept`, `Reject`, `Cancel`) canlı olarak telefon ekranına taşır.
- **Canlı IDE, Masaüstü Penceresi ve Yerel Uygulama Önizleme (`Live IDE & Preview` menüsü):**
  - Antigravity IDE/sohbet görüntüsünü CDP (`Page.captureScreenshot`) ile, **veya** açık herhangi bir Windows masaüstü penceresini (ör. Python/Tkinter, PyQt, Electron) ve tam ekranı sıfır ek bağımlılıkla Win32 API üzerinden yakalar.
  - Diski doldurmadan bellekte çalışan **Live Watch** (`2s / 3s / 5s`) canlı izleme anahtarı ve tek dokunuşla **Save Snapshot** desteği sunar.
  - Yerel web geliştirme sunucularını (`127.0.0.1:<port>`) HTML kök-göreli yol düzeltmesiyle Tailscale üzerinden güvenle önizler.
  - *Not:* Masaüstü / pencere yakalama özelliği **kilidi açık bir Windows oturumu** gerektirir (`Win+L` ile ekran kilitlendiğinde Windows DWM masaüstü çizimini durdurduğu için yakalanan kareler siyah görünebilir). Antigravity IDE/Sohbet CDP yakalaması ve canlı sohbet takibi ekran kilitliyken de çalışmaya devam eder.
- **Görselli HTML Rapor Arşivi (`Reports` sekmesi):** Çekilen ekran görüntülerini, `git diff --stat` özetini ve son konuşma akışını tek dosyada toplayan indirilebilir karanlık tema HTML raporları üretir ve arşivler.
- **Mobil Öncelikli Karanlık PWA:** Harici CDN kullanmayan, Android'de **"Ana Ekrana Ekle"** destekli karanlık tema arayüzü.
- **Otomatik Başlangıç Güvenlik Denetimi (`preflight.py`):** Başlamadan önce `pip-audit -r requirements.txt` ile CVE taraması yapar (açık varsa başlatmayı durdurur), katı `127.0.0.1` bağlantısını, CDP seçicilerini ve Tailscale durumunu doğrular.
- **Tek Tıkla Başlatıcılar:** Windows için `.bat` (`pythonw.exe`) ve Linux/macOS için `install.sh`, `start.sh`, `stop.sh` betikleri.

## Güvenlik Modeli

- **Üçüncü parti mesajlaşma platformu yok:** Telegram, harici sunucu veya aracı servis kullanılmaz.
- **Yalnızca yerel bağlantı (`127.0.0.1`):** Hem yerel web sunucusu (`127.0.0.1:8765`) hem de Antigravity IDE CDP portu (`127.0.0.1:9222`) kesinlikle sadece `127.0.0.1` adresine bağlanır (`0.0.0.0` asla kullanılmaz).
- **Yalnızca özel tailnet erişimi:** Uzak erişim sadece `tailscale serve --bg http://127.0.0.1:8765` üzerinden özel ağınıza açılır, genel internete asla açılmaz.

## Gereksinimler

- **Windows 11, macOS veya Linux** ve **Python 3.11+**
- Kurulu **Antigravity IDE**
- Hem bilgisayarınızda hem telefonunuzda **aynı hesapla** giriş yapılmış **Tailscale** (Tailscale Admin Console → DNS altından **MagicDNS** ve **HTTPS Certificates** açık olmalıdır)

## Kurulum

### Seçenek A — Windows 11 (Tek Tıkla)

1. **Projeyi indirin veya klonlayın:**
   ```powershell
   git clone https://github.com/MelihMavili/AntigravityRemote.git
   cd AntigravityRemote
   ```
   *(Veya GitHub'da **Code → Download ZIP** diyerek istediğiniz bir klasöre çıkarın.)*

2. **Kurulum sihirbazını çalıştırın:**
   **`install.bat`** dosyasına çift tıklayın; `.venv`, sabitlenmiş paketler, `pip-audit`, yerel `.bat` başlatıcıları, isteğe bağlı Masaüstü kısayolları, `tailscale serve` ve `preflight.py` otomatik kurulur.

3. **Başlatma ve Durdurma:**
   - Açık bir Antigravity IDE penceresi varsa kapatıp **`Antigravity_Remote_Baslat.bat`** dosyasına çift tıklayın.
   - Durdurmak için **`Antigravity_Remote_Durdur.bat`** dosyasına çift tıklayın.

### Seçenek B — Linux ve macOS

1. **Klonlayın ve kurun:**
   ```bash
   git clone https://github.com/MelihMavili/AntigravityRemote.git
   cd AntigravityRemote
   chmod +x install.sh start.sh stop.sh
   ./install.sh
   ```

2. **Başlatma ve Durdurma:**
   ```bash
   ./start.sh   # preflight.py çalıştırır, IDE'yi CDP ile açar, sunucuyu arka planda başlatır
   ./stop.sh    # Diğer Python süreçlerine dokunmadan yalnızca bu sunucuyu durdurur
   ```
   *(Linux'ta Antigravity IDE özel bir dizindeyse veya AppImage ise `./start.sh` öncesinde `export ANTIGRAVITY_IDE_BIN=/yol/antigravity-ide` tanımlayabilirsiniz.)*

3. **Telefonunuzdan açın:**
   - Telefonda Tailscale'in bağlı olduğundan emin olun.
   - Tarayıcıdan size özel `https://<cihaz>.<tailnet>.ts.net/` adresini açıp **"Ana Ekrana Ekle"** diyerek PWA olarak kullanın.

*(Not: Win32 harici masaüstü pencere yakalama şu an yalnızca Windows içindir; canlı sohbet, mesaj gönderme, uzaktan onay butonları, IDE CDP görüntüsü, görselli raporlar ve yerel web önizleme Windows, macOS ve Linux'un tamamında çalışır.)*

## Desteklenen Ajanlar (Çoklu Sağlayıcı Seçici)

Telefonunuzdaki **☰** menüsünün **Active Agent** bölümünden sunucuyu yeniden başlatmadan tek dokunuşla geçiş yapabilirsiniz:

| Ajan | Bağlantı Yöntemi | Bilgisayarda Hazırlık |
| :--- | :--- | :--- |
| **Antigravity IDE** | Yerel Transcript + CDP (`127.0.0.1:9222`) | `Antigravity_Remote_Baslat.bat` / `./start.sh` ile otomatik açılır |
| **OpenCode** | Yerel REST + SSE (`127.0.0.1:4096`) | `opencode serve --hostname 127.0.0.1 --port 4096` çalıştırın *(opsiyonel: `OPENCODE_SERVER_PASSWORD`, `OPENCODE_PORT`)* |
| **Claude Code (CLI)** | Yerel `claude -p --output-format stream-json` | `claude` CLI'nin `PATH` içinde kurulu olması yeterli *(opsiyonel: `CLAUDE_BIN`, `AGENT_WORKDIR`)* |
| **Codex (CLI)** | Yerel `codex exec --json` | `codex` CLI'nin `PATH` içinde kurulu olması yeterli *(opsiyonel: `CODEX_BIN`, `AGENT_WORKDIR`)* |
| **ChatGPT (Browser CDP)** | Yerel Chrome/Edge CDP (`127.0.0.1:9223`) | Chrome/Edge'i `--remote-debugging-port=9223 --remote-debugging-address=127.0.0.1` ile açıp `chatgpt.com` sekmesini açın *(opsiyonel: `CHATGPT_CDP_PORT`)* |

*(Başlangıçta varsayılan ajanı belirlemek için `REMOTE_DEFAULT_PROVIDER=opencode` — veya `claude_code`, `codex_cli`, `chatgpt_web` — ortam değişkenini kullanabilirsiniz.)*

## IDE Güncellemesi Sonrası Seçici Yenileme

Tüm DOM seçicileri `selectors.json` dosyasında tutulur. İleride bir Antigravity IDE güncellemesi arayüzü değiştirirse şu komutu çalıştırarak yeni seçicileri görebilirsiniz:
```powershell
.\.venv\Scripts\python.exe inspect_cdp.py
```

## Lisans

MIT Lisansı — detaylar için [LICENSE](LICENSE).
