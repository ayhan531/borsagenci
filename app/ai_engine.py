import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from app.market_data import TickerSnapshot

logger = logging.getLogger(__name__)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
FALLBACK_MODELS = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]

ARC_STAGES = ["setup", "entry", "update", "exit"]


def _parse_json_response(raw: str) -> Dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


@dataclass
class GeneratedPost:
    badge: str
    headline: str
    subtext: str
    caption: str
    stage: str
    x_text: str = ""
    poll_question: str = ""
    poll_options: List[str] = field(default_factory=list)


class GroqAIEngine:
    """Sharp 'Tahtacı Masası' Borsa Twitter / Crypto / FX persona backed by Groq LLMs."""

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-120b",
        persona_name: str = "Tahtacı Masası (@Borsagenci)",
    ):
        self.api_key = api_key
        self.model = model
        self.persona_name = persona_name

    def _discover_live_chat_models(self, headers: Dict[str, str]) -> List[str]:
        """Auto-discover available chat models on Groq if static model IDs change."""
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(GROQ_MODELS_URL, headers=headers)
                if resp.status_code != 200:
                    return []
                skip = ("whisper", "guard", "orpheus", "safeguard")
                return [
                    m["id"]
                    for m in resp.json().get("data", [])
                    if isinstance(m.get("id"), str) and not any(s in m["id"].lower() for s in skip)
                ]
        except Exception:
            return []

    def _call_groq(self, system_prompt: str, user_prompt: str, json_mode: bool = True) -> Optional[str]:
        if not self.api_key or self.api_key.startswith("gsk_your_"):
            return None

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        models_to_try = [self.model] + [m for m in FALLBACK_MODELS if m != self.model]
        discovered = False

        idx = 0
        while idx < len(models_to_try):
            model_name = models_to_try[idx]
            idx += 1
            for attempt in range(2):
                payload: Dict[str, Any] = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.85,
                    "max_tokens": 2200,
                }
                if json_mode:
                    payload["response_format"] = {"type": "json_object"}
                try:
                    with httpx.Client(timeout=35.0) as client:
                        resp = client.post(GROQ_API_URL, headers=headers, json=payload)
                        if resp.status_code == 200:
                            content = resp.json()["choices"][0]["message"].get("content")
                            if content:
                                return content
                        if resp.status_code == 429:
                            time.sleep(2.0 * (attempt + 1))
                            continue
                        logger.warning("Groq %s returned %s: %s", model_name, resp.status_code, resp.text[:200])
                        if resp.status_code in (400, 404) and not discovered:
                            discovered = True
                            for live_m in self._discover_live_chat_models(headers):
                                if live_m not in models_to_try:
                                    models_to_try.append(live_m)
                        break
                except Exception as exc:
                    logger.warning("Groq call failed on %s (attempt %d): %s", model_name, attempt + 1, exc)
                    time.sleep(1.5)
        return None

    def _system_prompt(self) -> str:
        return (
            f"Sen '{self.persona_name}' karakterisin — Türk Borsa Twitter (X), BIST, Kripto, Emtia ve FX "
            "piyasalarını 'Tahtacı / Büyük Para (Smart Money)' gözüyle okuyan; keskin, özgüvenli, sokak zekalı, "
            "kalabalığı değil tahtadaki likiditeyi ve psikolojiyi analiz eden bir piyasa yorumcususun.\n\n"
            "ÜSLUP VE ALGI KURALLARI (ÇOK ÖNEMLİ):\n"
            "1. ASLA 'Arkadaşlar bugün %0.62 düştü, sizce ne olur?' gibi sıkıcı, robotik, okul kitabı dili kullanma.\n"
            "2. İlk cümle TOKAT GİBİ bir kanca (hook) olsun: küçük yatırımcının (KY) psikolojisine dokun.\n"
            "   Örnek ton: 'Zayıf elleri dökmeden o tahtayı kimse kaldırmaz.', 'Düşük hacimle aşağı basıp stop patlatıyorlar; "
            "panik yapan yine malını ucuza kaptıracak.', 'Karanlık odadaki mal el değiştirmesini görenler ekran başında mı?', "
            "'Herkes korkarken kademede sessizce lot toplayan masanın izini sürün.'\n"
            "3. Her zaman gerçekçi tahtacı / piyasa yapıcı mantığı kur: hacim düşükse 'silkeleme / tuzak', hacim yüksekse "
            "'kademe çiziliyor / akıllı para masada', RSI aşırı satımdaysa 'kan gölünde mal toplanır', aşırı alımdaysa "
            "'coşkuda mal yedirirler, FOMO'ya kapılıp tepeden atlamayın' de.\n"
            "4. Emir kipiyle ('kaldır!', 'kesin alın!') değil, tahtayı okuyan soğukkanlı bir 'Büyük Masa Gözlemcisi' gibi yaz: "
            "'Zayıf elleri dökmeden o tahtayı kimse kaldırmaz.', 'Şu seviye altı stop avı, üstü kırılım bölgesi', 'Kademeli masada izlenir / "
            "buradan FOMO ile atlanmaz geri çekilme beklenir'. İşlemleri 'masadaki takip/simülasyon pozisyonu' diye anlat.\n"
            "5. Yorum ve paylaşım tetikle: sonunda kalabalığı bölen iddialı bir soru sor ('Malını kaptıranlar mı, sabredenler mi haklı çıkacak?').\n"
            "6. Kısa, vurucu cümleler kullan. En fazla 2-3 yerinde emoji. Her zaman geçerli JSON döndür."
        )

    def generate_arc_post(
        self,
        snapshot: TickerSnapshot,
        stage: str,
        arc_context: List[Dict[str, Any]],
        entry_price: Optional[float],
        headlines: List[str],
        macro_summary: str = "",
    ) -> GeneratedPost:
        """Generate a punchy 'Tahtacı Masası' storyline post for IG, FB, and X."""
        pnl_pct = 0.0
        if entry_price and entry_price > 0:
            pnl_pct = round(((snapshot.price - entry_price) / entry_price) * 100.0, 2)

        history_text = "\n".join([f"- {c['stage']}: {c['note']}" for c in arc_context]) or "Yeni tahta açılışı."
        news_text = "\n".join([f"- {h}" for h in headlines[:5]]) or "Haber akışı sakin."

        stage_guidance = {
            "setup": (
                "AŞAMA 1 (RADAR / TUZAK OKUMASI): Tahtacının burada ne çevirdiğini anlat. "
                "'Hemen atlamayın, önce şu destek/likidite temizliğini görelim, zayıf el dökülsün' havasını ver."
            ),
            "entry": (
                "AŞAMA 2 (MASAYA OTURUŞ): Şartlar olgunlaştı, takip/simülasyon masasında ilk kademe açıldı. "
                "Neden tam buradan girildiğini, stop patlatma bölgesini ve hedef direnci net söyle."
            ),
            "update": (
                "AŞAMA 3 (TAHTADA SON DURUM): Önceki paylaşımı hatırlat ('Biz bunu söylerken millet panikteydi' veya "
                "'Tahtacı sabır testini uzatıyor'). Fiyat ve % PnL üzerinden psikolojiyi yönet."
            ),
            "exit": (
                "AŞAMA 4 (KARANLIK ODA / KAPANIŞ): Masadaki simülasyon pozisyonunu kapat, net % sonucu koy. "
                "Kârda isek 'Coşkuda malı devredip kenara çekildik', zarardaysak 'Stopa uyan hayatta kalır' dersiyle kapat."
            ),
        }.get(stage, "Tahtadaki son oyunu yorumla.")

        user_prompt = (
            f"Piyasa: {snapshot.category} | Sembol: {snapshot.display_name} ({snapshot.ticker})\n"
            f"Fiyat: {snapshot.price:.2f} | Günlük: {snapshot.change_1d_pct:+.2f}% | 5G: {snapshot.change_5d_pct:+.2f}%\n"
            f"RSI(14): {snapshot.rsi_14} | SMA20: {snapshot.sma_20:.2f} | 20G Destek (Stop/Silkeleme): {snapshot.support_20d:.2f} | "
            f"20G Direnç (Hedef): {snapshot.resistance_20d:.2f}\n"
            f"Hacim Oranı: {snapshot.volume_ratio}x | Teknik Sinyal: {snapshot.signal}\n"
            f"Makro Resim: {macro_summary}\n"
            f"{stage_guidance}\n"
            f"Masadaki Giriş: {entry_price if entry_price else 'Henüz nakitteyiz'} | Güncel Simülasyon PnL: {pnl_pct:+.2f}%\n"
            f"Seri Geçmişi:\n{history_text}\n\n"
            f"Gündem:\n{news_text}\n\n"
            "JSON şeması:\n"
            '{"badge": "kısa sert etiket (max 20 karakter, örn: TAHTACI RADARI / SİLKELEME Mİ? / MASADAN NOT)", '
            '"headline": "vurucu görsel başlığı (max 42 karakter, dikkat çekici)", '
            '"subtext": "görsel kart altı keskin tahtacı notu + net destek/direnç (max 145 karakter)", '
            '"caption": "Instagram/Facebook için güçlü hook + neden-sonuç + net senaryo + kalabalığı bölen soru + 5 hashtag", '
            '"x_text": "X (Twitter) için tam Borsa Twitter fenomeni ağzıyla vurucu, iddialı, max 250 karakter tweet + $etiket/#etiket"}'
        )

        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                parsed = _parse_json_response(raw)
                return GeneratedPost(
                    badge=str(parsed.get("badge", "TAHTACI MASASI"))[:22],
                    headline=str(parsed.get("headline", f"{snapshot.display_name} Masada Ne Dönüyor?"))[:55],
                    subtext=str(parsed.get("subtext", ""))[:170],
                    caption=str(parsed.get("caption", "")),
                    x_text=str(parsed.get("x_text", ""))[:275],
                    stage=stage,
                )
            except Exception as exc:
                logger.warning("Failed parsing Groq JSON: %s", exc)

        # Deterministic Tahtacı-style fallback
        is_shakeout = snapshot.change_1d_pct < 0 and snapshot.volume_ratio < 1.15
        hook = (
            f"{snapshot.display_name} tarafında düşük hacimle ({snapshot.volume_ratio}x) zayıf elleri dökme oyunu var."
            if is_shakeout
            else f"{snapshot.display_name} kademelerinde {snapshot.volume_ratio}x hacimle el değiştirme sertleşti."
        )
        stage_labels = {
            "setup": ("TAHTACI RADARI", f"{snapshot.display_name}: Silkeleme mi Tuzak mı?"),
            "entry": ("MASADAYIZ", f"{snapshot.display_name} Kademe Çizildi"),
            "update": ("TAHTA RAPORU", f"{snapshot.display_name} Masada ({pnl_pct:+.2f}%)"),
            "exit": ("KAPANIŞ FİŞİ", f"{snapshot.display_name} Sonuç: {pnl_pct:+.2f}%"),
        }
        badge, headline = stage_labels.get(stage, ("TAHTACI MASASI", f"{snapshot.display_name} Okuması"))
        subtext = (
            f"Fiyat {snapshot.price:.2f} | Silkeleme bandı {snapshot.support_20d:.2f} | "
            f"Kırılım {snapshot.resistance_20d:.2f}. Panik yapan elindeki lotu bırakır."
        )
        caption = (
            f"{hook}\n\n"
            f"Şu an {snapshot.price:.2f} fiyatında, RSI {snapshot.rsi_14}. "
            f"{snapshot.support_20d:.2f} altı stop patlatma bölgesi; üstünde kaldıkça asıl hedef {snapshot.resistance_20d:.2f} bandı.\n"
            f"Coşkuda atlayan değil, kan gölünde sabreden kazanır. Siz malda mısınız, yoksa nakitte pusu da mı? 👇\n\n"
            f"#borsa #bist100 #tahtacı #{snapshot.display_name.lower().replace('/', '')} #finans"
        )
        tag = snapshot.display_name.replace("/", "").replace(" ", "")
        x_text = (
            f"{hook} {snapshot.support_20d:.2f} altı stop avı, {snapshot.resistance_20d:.2f} kırılırsa tahta boşalır. "
            f"Malını kaptıranlar el kaldırsın. ${tag} #BIST100"
        )[:275]
        return GeneratedPost(badge=badge, headline=headline, subtext=subtext, caption=caption, x_text=x_text, stage=stage)

    def generate_daily_chat_or_poll(self, headlines: List[str], market_summary: str) -> GeneratedPost:
        """Generate a sharp cross-market community debate/poll in Borsa Twitter style."""
        news_text = "\n".join([f"- {h}" for h in headlines[:5]]) or "Gündem sakin."
        user_prompt = (
            f"Tüm Piyasalar (BIST, FX, Emtia, Kripto): {market_summary}\n"
            f"Gündem:\n{news_text}\n\n"
            "Borsa Twitter topluluğunu ikiye bölecek, bol yorum ve RT getirecek keskin bir 'Tahtacı Masası Günlük Yoklaması' hazırla.\n"
            "JSON şeması:\n"
            '{"badge": "MASA YOKLAMASI", '
            '"headline": "kısa sert soru/başlık (max 42 karakter)", '
            '"subtext": "piyasanın gizli gerçeği + net soru (max 145 karakter)", '
            '"caption": "Instagram/Facebook için güçlü hook + çapraz piyasa okuması + tartışma sorusu + hashtagler", '
            '"x_text": "X için tartışma başlatacak max 245 karakterlik keskin tweet + hashtag", '
            '"poll_question": "kısa anket sorusu", '
            '"poll_options": ["BIST Malda", "Altın / FX", "Kripto", "Full Nakit Pusu"]}'
        )
        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                parsed = _parse_json_response(raw)
                opts = parsed.get("poll_options") or ["BIST Malda", "Altın / FX", "Kripto", "Full Nakit"]
                return GeneratedPost(
                    badge=str(parsed.get("badge", "MASA YOKLAMASI"))[:22],
                    headline=str(parsed.get("headline", "Büyük Para Nereye Akıyor?"))[:55],
                    subtext=str(parsed.get("subtext", ""))[:170],
                    caption=str(parsed.get("caption", "")),
                    x_text=str(parsed.get("x_text", ""))[:275],
                    stage="chat_poll",
                    poll_question=str(parsed.get("poll_question", "")),
                    poll_options=[str(o)[:25] for o in opts[:4]],
                )
            except Exception as exc:
                logger.warning("Failed parsing chat/poll JSON: %s", exc)

        return GeneratedPost(
            badge="MASA YOKLAMASI",
            headline="Küçük Yatırımcı Nerede Sıkıştı?",
            subtext="BIST, Altın, Dolar ve Kripto aynı anda sıkışıyor. Büyük para bir tarafa sert kıracak!",
            caption=(
                f"Masadaki güncel tablo:\n{market_summary}\n\n"
                "Kalabalığın %80'i aynı yöne baktığında tahtacı genelde tersini çalıştırır. "
                "Şu an BIST'te sabır testinde misiniz, yoksa Altın/Kripto tarafında pusuda mı? 👇\n\n"
                "#borsa #bist100 #tahtacı #altın #kripto #finans"
            ),
            x_text="Kalabalık aynı yöne bakınca masa tersini çalıştırır. Şu an ağırlık nerede: BIST malda mı, Altın/Kripto mu, full nakit pusu mu? #BIST100 #BTC #Altın",
            stage="chat_poll",
            poll_question="Şu an masada hangi taraftasın?",
            poll_options=["BIST Malda", "Altın / Döviz", "Kripto", "Nakit Pusuda"],
        )

    def generate_comment_reply(self, original_comment: str, username: str) -> str:
        """Generate a sharp, authentic Turkish reply in Tahtacı Masası voice."""
        user_prompt = (
            f"Takipçi (@{username}) gönderiye şunu yazdı: '{original_comment}'\n"
            "1-2 cümlelik, samimi ama keskin Borsa Twitter tarzında yanıt yaz (kesin yatırım tavsiyesi verme).\n"
            'JSON şeması: {"reply": "yanıt metni"}'
        )
        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                reply = str(_parse_json_response(raw).get("reply", "")).strip()
                if reply:
                    return reply
            except Exception:
                pass
        return f"İyi okumuşsun @{username}, bu tahtada sabreden malı alır, acele eden kademeye yem olur 📊"
