import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx

from app.market_data import TickerSnapshot

logger = logging.getLogger(__name__)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
FALLBACK_MODEL = "llama-3.1-8b-instant"

ARC_STAGES = ["setup", "entry", "update", "exit"]


@dataclass
class GeneratedPost:
    badge: str
    headline: str
    subtext: str
    caption: str
    stage: str
    poll_question: str = ""


class GroqAIEngine:
    """Persona-driven Turkish finance content generator backed by Groq free-tier LLMs."""

    def __init__(self, api_key: str, model: str = "llama-3.3-70b-versatile", persona_name: str = "Mert (BorsaGenç)"):
        self.api_key = api_key
        self.model = model
        self.persona_name = persona_name

    def _call_groq(self, system_prompt: str, user_prompt: str, json_mode: bool = True) -> Optional[str]:
        if not self.api_key or self.api_key.startswith("gsk_your_"):
            return None

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        for model_name in [self.model, FALLBACK_MODEL]:
            payload: Dict[str, Any] = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.75,
                "max_tokens": 700,
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            try:
                with httpx.Client(timeout=25.0) as client:
                    resp = client.post(GROQ_API_URL, headers=headers, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        return data["choices"][0]["message"]["content"]
                    logger.warning("Groq %s returned %s: %s", model_name, resp.status_code, resp.text[:200])
            except Exception as exc:
                logger.warning("Groq call failed on %s: %s", model_name, exc)
        return None

    def _system_prompt(self) -> str:
        return (
            f"Sen '{self.persona_name}' adında, samimi, gerçekçi, genç ve disiplinli bir Türk borsa/finans içerik üreticisisin. "
            "Borsa İstanbul (BIST) ve küresel piyasaları yakından takip edersin. "
            "Dil: Doğal, akıcı, abartısız günlük Türkçe. Emoji kullan ama aşırıya kaçma (2-4 adet). "
            "ÖNEMLİ KURAL: Asla kesin yatırım tavsiyesi verme; işlemlerini 'simülasyon / takip portföyü' olarak anlat. "
            "Her zaman geçerli JSON döndür."
        )

    def generate_arc_post(
        self,
        snapshot: TickerSnapshot,
        stage: str,
        arc_context: List[Dict[str, Any]],
        entry_price: Optional[float],
        headlines: List[str],
    ) -> GeneratedPost:
        """Generate a connected post for the current stage of a 3-5 post storyline."""
        pnl_pct = 0.0
        if entry_price and entry_price > 0:
            pnl_pct = round(((snapshot.price - entry_price) / entry_price) * 100.0, 2)

        history_text = "\n".join([f"- {c['stage']}: {c['note']}" for c in arc_context]) or "Yeni hikaye başlangıcı."
        news_text = "\n".join([f"- {h}" for h in headlines[:4]]) or "Gündem sakin."

        user_prompt = (
            f"Hisse: {snapshot.display_name} ({snapshot.ticker})\n"
            f"Güncel Fiyat: {snapshot.price:.2f} | Günlük: {snapshot.change_1d_pct:+.2f}% | 5G: {snapshot.change_5d_pct:+.2f}%\n"
            f"RSI(14): {snapshot.rsi_14} | SMA20: {snapshot.sma_20:.2f} | Hacim: {snapshot.volume_ratio}x | Sinyal: {snapshot.signal}\n"
            f"Hikaye Aşaması: {stage} (setup -> entry -> update -> exit)\n"
            f"Giriş Fiyatı: {entry_price if entry_price else 'Henüz yok'} | Simülasyon Kâr/Zarar: {pnl_pct:+.2f}%\n"
            f"Önceki Paylaşımlar:\n{history_text}\n\n"
            f"Güncel Piyasa Başlıkları:\n{news_text}\n\n"
            "Bu aşamaya uygun, önceki paylaşımlarla bağlantılı bir Instagram/Facebook gönderisi üret.\n"
            "JSON şeması:\n"
            '{"badge": "kısa etiket (max 20 karakter)", '
            '"headline": "görsel başlığı (max 45 karakter)", '
            '"subtext": "görsel içi özet yorum (max 140 karakter)", '
            '"caption": "Instagram/Facebook açıklama metni + hashtagler (3-5 cümle, doğal Türkçe)"}'
        )

        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                parsed = json.loads(raw)
                return GeneratedPost(
                    badge=str(parsed.get("badge", stage.upper()))[:22],
                    headline=str(parsed.get("headline", f"{snapshot.display_name} Analiz"))[:60],
                    subtext=str(parsed.get("subtext", ""))[:180],
                    caption=str(parsed.get("caption", "")),
                    stage=stage,
                )
            except Exception as exc:
                logger.warning("Failed parsing Groq JSON: %s", exc)

        # Clean deterministic fallback when GROQ_API_KEY is not configured yet
        stage_labels = {
            "setup": ("RADARDA", f"{snapshot.display_name} Teknik Görünüm"),
            "entry": ("SİMÜLASYON ALIM", f"{snapshot.display_name} Takip Girişi"),
            "update": ("POZİSYON GÜNCELLEME", f"{snapshot.display_name} Son Durum ({pnl_pct:+.2f}%)"),
            "exit": ("KAPANIŞ", f"{snapshot.display_name} Sonuç: {pnl_pct:+.2f}%"),
        }
        badge, headline = stage_labels.get(stage, ("ANALİZ", f"{snapshot.display_name} Güncelleme"))
        subtext = (
            f"Fiyat {snapshot.price:.2f} | RSI {snapshot.rsi_14} | Hacim {snapshot.volume_ratio}x. "
            f"Simülasyon portföyü takibi ({stage})."
        )
        caption = (
            f"{headline} 📊\n\n"
            f"{snapshot.display_name} şu an {snapshot.price:.2f} seviyesinde ({snapshot.change_1d_pct:+.2f}%). "
            f"RSI(14) {snapshot.rsi_14} ve hacim ortalamanın {snapshot.volume_ratio}x katında.\n"
            f"Sizce bu hareket devam eder mi? Yorumlarda buluşalım 👇\n\n"
            f"#borsa #bist100 #{snapshot.display_name.lower()} #finans #ekonomi"
        )
        return GeneratedPost(badge=badge, headline=headline, subtext=subtext, caption=caption, stage=stage)

    def generate_daily_chat_or_poll(self, headlines: List[str], market_summary: str) -> GeneratedPost:
        """Generate a casual daily post or interactive poll for organic engagement."""
        news_text = "\n".join([f"- {h}" for h in headlines[:4]]) or "Gündem sakin."
        user_prompt = (
            f"Piyasa Özeti: {market_summary}\n"
            f"Gündem:\n{news_text}\n\n"
            "Takipçilerle etkileşimi artıracak samimi bir günlük sohbet veya anket gönderisi hazırla.\n"
            "JSON şeması:\n"
            '{"badge": "GÜNÜN ANKETİ veya GÜNLÜK SOHBET", '
            '"headline": "kısa dikkat çekici başlık (max 45 karakter)", '
            '"subtext": "anket sorusu veya kısa düşünce (max 140 karakter)", '
            '"caption": "samimi açıklama + takipçilere soru + hashtagler", '
            '"poll_question": "hikaye anketi sorusu (kısa)"}'
        )
        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                parsed = json.loads(raw)
                return GeneratedPost(
                    badge=str(parsed.get("badge", "GÜNÜN ANKETİ"))[:22],
                    headline=str(parsed.get("headline", "Piyasa Nabzı"))[:60],
                    subtext=str(parsed.get("subtext", ""))[:180],
                    caption=str(parsed.get("caption", "")),
                    stage="chat_poll",
                    poll_question=str(parsed.get("poll_question", "")),
                )
            except Exception as exc:
                logger.warning("Failed parsing chat/poll JSON: %s", exc)

        return GeneratedPost(
            badge="GÜNÜN ANKETİ",
            headline="Bugün Piyasa Ne Yapar?",
            subtext="Endeks yönü için senin tahminin ne? Yorumlarda yaz!",
            caption=(
                "Günaydın ekip ☕️ Piyasalar açılırken nabzı tutalım!\n"
                "Bugün BIST tarafında alıcılı mı yoksa yatay bir seyir mi bekliyorsunuz?\n"
                "Tahminlerinizi aşağıya bırakın 👇\n\n#borsa #bist100 #yatırım #anket"
            ),
            stage="chat_poll",
            poll_question="Bugün BIST 100 yönü sence ne olur?",
        )

    def generate_comment_reply(self, original_comment: str, username: str) -> str:
        """Generate a short, natural Turkish reply to a follower's comment."""
        user_prompt = (
            f"Takipçi (@{username}) gönderiye şu yorumu yazdı: '{original_comment}'\n"
            "Kısa (1-2 cümle), samimi, yatırım tavsiyesi vermeden yanıt yaz.\n"
            'JSON şeması: {"reply": "yanıt metni"}'
        )
        raw = self._call_groq(self._system_prompt(), user_prompt, json_mode=True)
        if raw:
            try:
                return str(json.loads(raw).get("reply", "")).strip()
            except Exception:
                pass
        return f"Değerli yorumun için teşekkürler @{username}! Piyasayı birlikte takip etmeye devam 📊"
