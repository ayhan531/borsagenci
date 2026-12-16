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
    groq_model: str = "openai/gpt-oss-120b"

    # Mode & Platform Toggles
    dry_run: bool = True
    publish_mode: str = "all"  # all | buffer | meta_graph | x | webhook | instagrapi
    enable_buffer: bool = True
    enable_meta_graph: bool = True
    enable_x: bool = True
    enable_webhook: bool = True
    enable_instagrapi: bool = False

    # Direct Buffer GraphQL API (https://api.buffer.com/graphql)
    buffer_api_key: str = ""

    # Webhook Bridge (Make.com / Zapier / n8n -> IG + FB + Buffer/X)
    webhook_url: str = ""
    webhook_secret: str = ""

    # Meta Graph API (Instagram Business + Facebook Page)
    meta_page_access_token: str = ""
    meta_page_id: str = ""
    ig_business_account_id: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    public_base_url: str = "http://localhost:8000"

    # X / Twitter Official API v2 (OAuth 1.0a User Context)
    x_api_key: str = ""
    x_api_secret: str = ""
    x_access_token: str = ""
    x_access_token_secret: str = ""
    x_bearer_token: str = ""

    # Unofficial Instagrapi (Optional)
    ig_username: str = ""
    ig_password: str = ""
    ig_2fa_seed: str = ""

    # Persona & Market
    persona_name: str = "Tahtacı Masası (@Borsagenci)"
    timezone: str = "Europe/Istanbul"
    watchlist: str = (
        "XU100.IS,THYAO.IS,ASELS.IS,GARAN.IS,AKBNK.IS,EREGL.IS,KCHOL.IS,BIMAS.IS,"
        "USDTRY=X,EURTRY=X,DX-Y.NYB,"
        "GC=F,SI=F,BZ=F,"
        "BTC-USD,ETH-USD,SOL-USD"
    )

    # Safety Caps
    max_daily_follows: int = 15
    max_daily_unfollows: int = 15
    max_daily_comments: int = 12
    enable_auto_engagement: bool = False

    # Persistence & Cleanup
    database_url: str = ""
    media_retention_hours: int = 48

    # Server
    admin_token: str = ""
    port: int = 8000
    data_dir: Path = Path("data")
    output_dir: Path = Path("data/output")

    @property
    def watchlist_tickers(self) -> List[str]:
        return [t.strip() for t in self.watchlist.split(",") if t.strip()]

    @property
    def db_path(self) -> Path:
        return self.data_dir / "borsagenci.db"


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.output_dir.mkdir(parents=True, exist_ok=True)
