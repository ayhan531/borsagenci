# BorsaGenç — 7/24 Çoklu Piyasa (BIST, FX, Emtia, Kripto) AI Sosyal Medya Yöneticisi

Groq (ücretsiz katman LLM) ile güçlendirilmiş; **BIST, Döviz (FX), Emtia (Altın/Gümüş/Petrol) ve Kripto** piyasalarını bir bütün olarak takip eden, topluluğa samimi ve neden-sonuçlu yorumlar yapan, **4 aşamalı bağlantılı hikaye serileri** (`setup` → `entry` → `update` → `exit`), günlük sohbet/anket hikayeleri ve Reels üreten 7/24 Render otomasyonu.

## Öne Çıkan Özellikler
- **Tüm Piyasalar Tek Çatı Altında (`market_data.py`):**
  - **BIST:** `XU100.IS`, `THYAO.IS`, `ASELS.IS`, `GARAN.IS`, `AKBNK.IS`, `EREGL.IS`, `KCHOL.IS`, `BIMAS.IS`
  - **FX:** `USDTRY=X`, `EURTRY=X`, `DX-Y.NYB`
  - **Emtia:** `GC=F` (Ons Altın), `SI=F` (Gümüş), `BZ=F` (Brent Petrol)
  - **Kripto:** `BTC-USD`, `ETH-USD`, `SOL-USD`
  - Her varlık için fiyat, % değişim, RSI(14), SMA20/50, 20 günlük destek/direnç ve hacim oranını hesaplar; Google News TR başlıklarıyla birleştirir.
- **İnsansı Topluluk Dili & Kategori Rotasyonu (`ai_engine.py`, `orchestrator.py`):**
  - Her seri `BIST → KRIPTO → EMTIA → FX` rotasyonuyla döner.
  - Yapay zeka; "hemen atlamayın, şu destek kırılmazsa kademeli izleyin" tarzında neden-sonuçlu, destek/direnç temelli senaryo yorumları üretir.
- **Sertleştirilmiş Meta Graph API (`meta_graph.py`):**
  - Hem **Instagram Business** hem **Facebook Sayfası** için Feed, Story ve Reels yayınlar.
  - Reels/medya container durumunu (`FINISHED`) kontrol eder, hata/ağ kesintisinde otomatik yeniden dener.
  - `/health/meta` endpoint'i ile IG + FB bağlantısını tek tıkla doğrular.
- **7/24 Zamanlama (`Europe/Istanbul`) & Otomatik Temizlik:**
  - `10:15` — Sabah serisi (Feed + Story)
  - `14:30` — Gün ortası çapraz piyasa sohbet / anket Story
  - `18:20` — Akşam Reels + Facebook Video
  - `21:30` — Gece Kripto / Küresel FX & Altın serisi
  - `*/3 saat` — Yorum yanıtlama (`ENABLE_AUTO_ENGAGEMENT=true` ise)
  - Eski PNG/MP4 dosyaları `MEDIA_RETENTION_HOURS=48` sonunda otomatik silinir.

## "Arkamı Dönüp Gideyim, Hiç Sorun Çıkmasın" İçin Zorunlu 2 Ayar
1. **Resmi Meta Graph API (`PUBLISH_MODE=meta_graph`) + Süresiz Page Token:**
   - Instagram hesabınızı **Profesyonel/İşletme (Business)** hesabına geçirip Facebook Sayfanıza bağlayın.
   - Meta Developer Panelinden aldığınız kullanıcı token'ını **Never-Expiring (Süresiz) Page Access Token**'a çevirip `META_PAGE_ACCESS_TOKEN` olarak Render'a girin. (Şifre ile çalışan `instagrapi` bulut sunucularda doğrulama/ban riski taşır; sorunsuz 7/24 çalışma için `meta_graph` şarttır.)
2. **Render Free Plan Uyumasını Önleme:**
   - Render ücretsiz planı 15 dakika istek gelmezse uyur. Ücretsiz bir uptime servisiyle (örn. UptimeRobot) `https://<uygulamaniz>.onrender.com/health` adresine **5 dakikada bir** GET isteği attırın; böylece zamanlayıcı 7/24 kesintisiz çalışır.

## Güvenlik
- Şifre ve token'ları **asla GitHub'a koymayın**; tüm gizli değerleri Render Dashboard → **Environment** sekmesinden girin.

## Yerel Test
```bash
pip install -r requirements.txt
python -m pytest -v
uvicorn app.main:app --reload
```
