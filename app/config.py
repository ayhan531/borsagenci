from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # AI (Groq)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Mode
    dry_run: bool = True
    publish_mode: str = "meta_graph"  # meta_graph | instagrapi | both

    # Meta Graph API
    meta_page_access_token: str = ""
    meta_page_id: str = ""
    ig_business_account_id: str = ""
    public_base_url: str = "http://localhost:8000"

    # Unofficial Instagrapi
    ig_username: str = ""
    ig_password: str = ""
    ig_2fa_seed: str = ""

    # Persona & Market
    persona_name: str = "Mert (BorsaGenç)"
    timezone: str = "Europe/Istanbul"
    watchlist: str = (
        "THYAO.IS,ASELS.IS,GARAN.IS,AKBNK.IS,EREGL.IS,"
        "KCHOL.IS,SASA.IS,BIMAS.IS,XU100.IS,USDTRY=X,GC=F,BTC-USD"
    )

    # Safety Caps
    max_daily_follows: int = 15
    max_daily_unfollows: int = 15
    max_daily_comments: int = 12
    enable_auto_engagement: bool = False

    # Server
    admin_token: str = ""
    port: int = 8000
    data_dir: Path = Path("data")
    output_dir: Path = Path("output")

    @property
    def watchlist_tickers(self) -> List[str]:
        return [t.strip() for t in self.watchlist.split(",") if t.strip()]

    @property
    def db_path(self) -> Path:
        return self.data_dir / "borsagenci.db"


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.output_dir.mkdir(parents=True, exist_ok=True)
