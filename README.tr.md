# Antigravity Remote

> **Dil:** [English](README.md) | Türkçe

Windows 11 üzerindeki Antigravity IDE'yi yalnızca kendi özel Tailscale ağınız (`tailscale serve`) üzerinden telefonunuzdan izlemenizi ve kontrol etmenizi sağlayan hafif, güvenlik odaklı, kendi sunucunuzda çalışan (self-hosted) web paneli.

## Güvenlik Modeli

- **Üçüncü parti mesajlaşma platformu yok:** Telegram, harici sunucu veya aracı servis kullanılmaz.
- **Yalnızca yerel bağlantı (`127.0.0.1`):** Hem yerel web sunucusu (`127.0.0.1:8765`) hem de Antigravity IDE CDP portu (`127.0.0.1:9222`) kesinlikle sadece `127.0.0.1` adresine bağlanır (`0.0.0.0` asla kullanılmaz).
- **Otomatik başlangıç CVE denetimi:** `preflight.py`, sunucu başlamadan önce `pip-audit -r requirements.txt` çalıştırır; bilinen bir güvenlik açığı varsa başlatmayı durdurur ve güncellenmesi gereken paketleri listeler.
- **Yalnızca özel tailnet erişimi:** Uzak erişim sadece `tailscale serve --bg http://127.0.0.1:8765` üzerinden özel ağınıza açılır, genel internete asla açılmaz.

## Hızlı Kurulum (Windows 11)

1. **Sanal ortamı oluşturun ve sabitlenmiş bağımlılıkları kurun:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m pip install pip-audit
   ```

2. **Anonim şablonlardan kendi yerel `.bat` başlatıcılarınızı oluşturun:**
   - `Antigravity_Remote_Baslat.example.bat` dosyasını `Antigravity_Remote_Baslat.bat` olarak kopyalayın.
   - `Antigravity_Remote_Durdur.example.bat` dosyasını `Antigravity_Remote_Durdur.bat` olarak kopyalayın.
   - Her iki `.bat` dosyasında da `YOUR_PROJECT_DIR_HERE` kısmını proje klasörünüzün tam yoluyla değiştirin (ör. `C:\Users\Adiniz\Projects\AntigravityRemote`).
   - İsterseniz tek tıkla erişim için iki `.bat` dosyasını Masaüstü'ne de kopyalayabilirsiniz.

3. **Tailscale kurulumu:**
   - Windows bilgisayarınıza ve telefonunuza Tailscale kurup **aynı hesapla** oturum açın.
   - Tailscale yönetim panelinde (Admin Console → DNS) **MagicDNS** ve **HTTPS Certificates** seçeneklerini açın.
   - PowerShell'de şu komutları çalıştırın:
     ```powershell
     tailscale serve --bg http://127.0.0.1:8765
     tailscale serve status
     ```

4. **Başlatın ve CDP seçicilerini doğrulayın:**
   - Açık bir Antigravity IDE penceresi varsa kapatın ve `Antigravity_Remote_Baslat.bat` dosyasına çift tıklayın.
   - Canlı IDE üzerinde DOM seçicilerini ve sağlık kontrollerini doğrulayın:
     ```powershell
     .\.venv\Scripts\python.exe inspect_cdp.py
     .\.venv\Scripts\python.exe preflight.py
     ```

5. **Telefonunuzdan açın:**
   - Telefonda Tailscale bağlıyken `https://<cihaz-adiniz>.<tailnet-adiniz>.ts.net/` adresine girin.
   - Android Chrome'da **"Ana Ekrana Ekle"** (Add to Home Screen) ile karanlık temalı PWA olarak kullanabilirsiniz.
