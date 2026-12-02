# BorsaGenç — 7/24 Yapay Zeka Borsa & Sosyal Medya Yöneticisi

Groq (ücretsiz katman LLM) ile güçlendirilmiş, Borsa İstanbul (BIST) ve küresel piyasaları takip eden, **birbiriyle bağlantılı 3-5 gönderilik hikaye serileri** (Kurulum → Simülasyon Alım → Güncelleme → Kâr/Zarar Kapanışı), günlük sohbet/anket hikayeleri ve Reels üreten, Render üzerinde 7/24 çalışmaya hazır Python otomasyon sistemi.

## Özellikler
- **Gerçek Zamanlı Piyasa Tarayıcı (`yfinance` + RSS):** `THYAO.IS`, `ASELS.IS`, `GARAN.IS`, `XU100.IS`, `USDTRY=X`, `GC=F`, `BTC-USD` verilerini, RSI(14), SMA20/50 ve hacim oranlarını çeker; Google News TR finans başlıklarını okur.
- **Bağlantılı Hikaye Motoru (SQLite + Groq):** Her hisse için 4 aşamalı (`setup` → `entry` → `update` → `exit`) bağlantılı bir takip serisi kurar ve simülasyon portföyü kâr/zararını hesaplar.
- **Otomatik Görsel & Reels Üretimi:** Koyu tema teknik analiz grafikleri (`1080x1350` Feed, `1080x1920` Story) ve `ffmpeg` ile MP4 Reels üretir.
- **7/24 Zamanlayıcı (`Europe/Istanbul`):**
  - Hafta içi `10:15` — Sabah hisse serisi (Feed + Story)
  - Her gün `14:30` — Günlük sohbet / anket Story
  - Hafta içi `18:20` — Kapanış güncellemesi / Reels
  - Hafta sonu `13:00` — Haftalık izleme listesi
  - 3 saatte bir — Güvenli, günlük limitli etkileşim/yorum yanıtlama (`ENABLE_AUTO_ENGAGEMENT=true` ise)

## Güvenlik ve Hesap Bağlantısı Hakkında Önemli Not
1. **Şifrelerinizi asla GitHub'a koymayın:** `.env` dosyası `.gitignore` içindedir. Tüm şifre ve API anahtarlarını Render Dashboard → **Environment** sekmesinden ekleyin.
2. **Meta Graph API vs `instagrapi`:**
   - **Önerilen (`PUBLISH_MODE=meta_graph`):** Instagram hesabınızı **Profesyonel/İşletme (Business)** hesabına çevirip Facebook Sayfanıza bağlayın. Resmi Meta Graph API, Render gibi bulut sunucularda ban/doğrulama riski olmadan 7/24 Feed, Story, Reels ve yorum yanıtı paylaşır. (Not: Resmi API başka kullanıcıları otomatik takip etme/takipten çıkmayı desteklemez.)
   - **Opsiyonel (`PUBLISH_MODE=instagrapi`):** Kullanıcı adı/şifre ile giriş yapar. Render gibi veri merkezi IP'lerinde Instagram güvenlik doğrulaması (2FA/checkpoint) veya kısıtlama tetikleyebilir; bu yüzden günlük düşük limitler (`MAX_DAILY_FOLLOWS=15`) tanımlıdır.

## Render'da 7/24 Deploy Adımları
1. Bu repoyu Render'da **New → Blueprint** veya **New → Web Service (Docker)** olarak bağlayın (`render.yaml` hazırdır).
2. Render Environment Variables kısmına şunları ekleyin:
   - `GROQ_API_KEY`: [console.groq.com](https://console.groq.com/keys) üzerinden ücretsiz alınan anahtar
   - `PUBLIC_BASE_URL`: Render uygulamanızın URL'si (örn. `https://borsagenci.onrender.com`)
   - `DRY_RUN`: İlk test için `true`, gerçek paylaşım için `false`
   - `PUBLISH_MODE`: `meta_graph` veya `instagrapi`
   - Seçtiğiniz moda göre `META_PAGE_ACCESS_TOKEN`, `META_PAGE_ID`, `IG_BUSINESS_ACCOUNT_ID` veya `IG_USERNAME`, `IG_PASSWORD`
3. Render ücretsiz planda uyumasını önlemek için harici bir uptime servisiyle (örn. UptimeRobot) `/health` endpoint'ine 5 dakikada bir ping atabilirsiniz.

## Yerel Test
```bash
pip install -r requirements.txt
cp .env.example .env
pytest
uvicorn app.main:app --reload
```
Manuel tetikleme için: `POST /trigger/storyline`, `POST /trigger/poll`, `POST /trigger/reel`.
