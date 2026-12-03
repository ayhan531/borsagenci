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
    """Human-like Turkish market community persona backed by Groq free-tier LLMs."""

    def __init__(self, api_key: str, model: str = "openai/gpt-oss-120b", persona_name: str = "Mert (BorsaGenç)"):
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
                    "temperature": 0.78,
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
            f"Sen '{self.persona_name}' adında, Borsa İstanbul (BIST), Döviz (FX), Emtia (Altın/Gümüş/Petrol) ve "
            "Kripto (BTC/ETH/SOL) piyasalarını bir bütün olarak okuyan, Instagram, Facebook ve X (Twitter) topluluğuna "
            "samimi ve mantıklı yorumlar yapan gerçekçi bir piyasa yorumcususun.\n"
            "TARZIN:\n"
            "- Sanki yakın bir yatırımcı topluluğuyla sohbet ediyormuş gibi konuş ('Arkadaşlar', 'Ekip', 'Bakın burada acele etmeyin', 'Şu an beklemek daha sağlıklı', 'Burayı hacimli kırarsa şu senaryo çalışır').\n"
            "- Her zaman NEDEN-SONUÇ ilişkisi kur (ör. DXY yükseldiği için ons altında baskı var, veya hacim arttığı için tepki geliyor).\n"
            "- Net senaryo ve aksiyon dili kullan: 'Al/Ekle', 'Bekle/İzle', 'Kâr al/Temkinli ol' gibi duruşunu destek ve direnç seviyelerine bağlayarak anlat; işlemlerini şeffaf şekilde takip/simülasyon portföyü üzerinden örnekle.\n"
            "- Robotik kalıplardan kaçın, doğal günlük Türkçe ve 2-4 adet yerinde emoji kullan.\n"
            "- Her zaman geçerli JSON döndür."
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
        """Generate a connected community post for Instagram/Facebook and X/Twitter."""
        pnl_pct = 0.0
        if entry_price and entry_price > 0:
            pnl_pct = round(((snapshot.price - entry_price) / entry_price) * 100.0, 2)

        history_text = "\n".join([f"- {c['stage']}: {c['note']}" for c in arc_context]) or "Yeni seri başlangıcı."
        news_text = "\n".join([f"- {h}" for h in headlines[:5]]) or "Gündem sakin."

        stage_guidance = {
            "setup": "Topluluğa bu varlığı neden radara aldığını anlat. 'Hemen atlamayın, şu destek/direnç kırılımını bekleyelim' gibi mantıklı neden-sonuç kur.",
            "entry": "Şartların oluştuğunu ve takip/simülasyon portföyüne kademeli giriş yaptığını anlat. Stop ve hedef mantığını paylaş.",
            "update": "Önceki paylaşımı hatırlat, fiyatın neden böyle hareket ettiğini yorumla ('beklediğimiz gibi oldu' veya 'piyasa baskısı yüzünden sabırla bekliyoruz').",
            "exit": "Simülasyon pozisyonunu kapat, net % kâr/zararı paylaş, topluluğa bu işlemden çıkarılacak dersi ve sıradaki planı anlat.",
        }.get(stage, "Güncel durumu yorumla.")

        user_prompt = (
            f"Kategori: {snapshot.category} | Varlık: {snapshot.display_name} ({snapshot.ticker})\n"
            f"Fiyat: {snapshot.price:.2f} | Günlük: {snapshot.change_1d_pct:+.2f}% | 5G: {snapshot.change_5d_pct:+.2f}%\n"
            f"RSI(14): {snapshot.rsi_14} | SMA20: {snapshot.sma_20:.2f} | 20G Destek: {snapshot.support_20d:.2f} | 20G Direnç: {snapshot.resistance_20d:.2f}\n"
            f"Hacim Oranı: {snapshot.volume_ratio}x | Teknik Sinyal: {snapshot.signal}\n"
            f"Makro Görünüm: {macro_summary}\n"
            f"Hikaye Aşaması: {stage} -> {stage_guidance}\n"
            f"Giriş Fiyatı: {entry_price if entry_price else 'Henüz yok'} | Simülasyon Kâr/Zarar: {pnl_pct:+.2f}%\n"
            f"Önceki Paylaşımlar:\n{history_text}\n\n"
            f"Piyasa Gündemi:\n{news_text}\n\n"
            "JSON şeması:\n"
            '{"badge": "kısa etiket (max 20 karakter)", '
            '"headline": "görsel başlığı (max 45 karakter)", '
            '"subtext": "görsel içi net topluluk yorumu ve destek/direnç notu (max 150 karakter)", '
            '"caption": "Instagram/Facebook için samimi, neden-sonuçlu, alın/bekleyin/izleyin tarzı senaryo anlatımı + soru + 5 hashtag (4-6 cümle)", '
            '"x_text": "X (Twitter) için vurucu, doğal, max 250 karakterlik özet tweet + 2 etiket"}'
        )

        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                parsed = _parse_json_response(raw)
                return GeneratedPost(
                    badge=str(parsed.get("badge", f"{snapshot.category} {stage.upper()}"))[:22],
                    headline=str(parsed.get("headline", f"{snapshot.display_name} Analiz"))[:60],
                    subtext=str(parsed.get("subtext", ""))[:180],
                    caption=str(parsed.get("caption", "")),
                    x_text=str(parsed.get("x_text", ""))[:275],
                    stage=stage,
                )
            except Exception as exc:
                logger.warning("Failed parsing Groq JSON: %s", exc)

        stance = (
            "destek üzerinde kaldıkça kademeli takip mantıklı"
            if snapshot.signal == "BULLISH"
            else "acele etmeyip beklemek daha sağlıklı"
        )
        stage_labels = {
            "setup": (f"{snapshot.category} RADAR", f"{snapshot.display_name}: Sabırla İzliyoruz"),
            "entry": ("TAKİP GİRİŞİ", f"{snapshot.display_name} Kademeli Başlangıç"),
            "update": ("GÜNCELLEME", f"{snapshot.display_name} Durum ({pnl_pct:+.2f}%)"),
            "exit": ("KAPANIŞ RAPORU", f"{snapshot.display_name} Sonuç: {pnl_pct:+.2f}%"),
        }
        badge, headline = stage_labels.get(stage, (snapshot.category, f"{snapshot.display_name} Yorum"))
        subtext = (
            f"Fiyat {snapshot.price:.2f} | Destek {snapshot.support_20d:.2f} - Direnç {snapshot.resistance_20d:.2f}. "
            f"Şu an {stance}."
        )
        caption = (
            f"Ekip selam 👋 {snapshot.display_name} tarafında fiyat {snapshot.price:.2f} ({snapshot.change_1d_pct:+.2f}%). "
            f"20 günlük destek {snapshot.support_20d:.2f}, direnç {snapshot.resistance_20d:.2f} seviyesinde. "
            f"RSI {snapshot.rsi_14} ve hacim {snapshot.volume_ratio}x iken {stance}. "
            f"Siz ne düşünüyorsunuz, alım için erken mi yoksa tam zamanı mı? 👇\n\n"
            f"#borsa #finans #{snapshot.display_name.lower().replace('/', '')} #ekonomi #yatırım"
        )
        x_tag = snapshot.display_name.replace("/", "").replace(" ", "")
        x_text = (
            f"📊 {snapshot.display_name} {snapshot.price:.2f} ({snapshot.change_1d_pct:+.2f}%). "
            f"Destek {snapshot.support_20d:.2f}, Direnç {snapshot.resistance_20d:.2f}. "
            f"Şu an {stance}. Siz ne taraftasınız? #{x_tag} #BIST100"
        )[:275]
        return GeneratedPost(badge=badge, headline=headline, subtext=subtext, caption=caption, x_text=x_text, stage=stage)

    def generate_daily_chat_or_poll(self, headlines: List[str], market_summary: str) -> GeneratedPost:
        """Generate a cross-market (BIST + FX + Emtia + Crypto) community chat or poll."""
        news_text = "\n".join([f"- {h}" for h in headlines[:5]]) or "Gündem sakin."
        user_prompt = (
            f"Tüm Piyasalar Özeti (BIST, FX, Emtia, Kripto): {market_summary}\n"
            f"Gündem:\n{news_text}\n\n"
            "Topluluğa BIST, Dolar, Altın ve Bitcoin dengesini özetleyen; 'şu an nakitte beklemek mi, altın/kripto mu, yoksa BIST mi' "
            "şeklinde samimi bir günlük sohbet + anket gönderisi hazırla.\n"
            "JSON şeması:\n"
            '{"badge": "PİYASA NABZI veya GÜNÜN ANKETİ", '
            '"headline": "kısa dikkat çekici başlık (max 45 karakter)", '
            '"subtext": "kısa neden-sonuç yorumu ve soru (max 150 karakter)", '
            '"caption": "Instagram/Facebook açıklaması + soru + hashtagler", '
            '"x_text": "X (Twitter) anket sorusu (max 240 karakter)", '
            '"poll_question": "hikaye anketi sorusu", '
            '"poll_options": ["BIST Hisseleri", "Altın / FX", "Kripto", "Nakit Bekle"]}'
        )
        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                parsed = _parse_json_response(raw)
                opts = parsed.get("poll_options") or ["BIST", "Altın/FX", "Kripto", "Nakitte Bekle"]
                return GeneratedPost(
                    badge=str(parsed.get("badge", "PİYASA NABZI"))[:22],
                    headline=str(parsed.get("headline", "BIST, Altın, Kripto?"))[:60],
                    subtext=str(parsed.get("subtext", ""))[:180],
                    caption=str(parsed.get("caption", "")),
                    x_text=str(parsed.get("x_text", ""))[:275],
                    stage="chat_poll",
                    poll_question=str(parsed.get("poll_question", "")),
                    poll_options=[str(o)[:25] for o in opts[:4]],
                )
            except Exception as exc:
                logger.warning("Failed parsing chat/poll JSON: %s", exc)

        return GeneratedPost(
            badge="PİYASA NABZI",
            headline="Bugün Parayı Nereye Park Ettiniz?",
            subtext="BIST, Altın, Döviz ve Kripto arasında bugün en güçlü duran hangisi? Yorumda buluşalım!",
            caption=(
                f"Ekip günün özeti geldi ☕️\n{market_summary}\n\n"
                "Böyle günlerde acele edip tüm parayı tek yere bağlamak yerine kademeli gitmek hayat kurtarır. "
                "Siz şu an BIST tarafında mı bekliyorsunuz yoksa Altın/Kripto mu ağırlıklı? Yorumlara yazın 👇\n\n"
                "#borsa #bist100 #altın #kripto #dolar #finans"
            ),
            x_text="Ekip günün anketi 📊 BIST, Altın/Döviz ve Kripto arasında şu an ağırlığınız nerede? #BIST100 #BTC #Altın",
            stage="chat_poll",
            poll_question="Şu an ağırlığın nerede? BIST / Altın / Kripto",
            poll_options=["BIST Hisseleri", "Altın / Döviz", "Kripto", "Nakitte Bekle"],
        )

    def generate_comment_reply(self, original_comment: str, username: str) -> str:
        """Generate a short, natural Turkish reply to a follower's comment."""
        user_prompt = (
            f"Topluluk üyesi (@{username}) gönderiye şu yorumu yazdı: '{original_comment}'\n"
            "Kısa (1-2 cümle), samimi, mantıklı, kesin yatırım tavsiyesi vermeden insan gibi yanıt yaz.\n"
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
        return f"Katılıyorum @{username}, kademeli ve sabırlı kalmak en sağlıklısı. Takipteyiz 📊"
