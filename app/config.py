"""Application settings loaded from environment / .env file."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Database
    database_url: str = "postgresql+asyncpg://sync_user:sync_pass@localhost:5432/sync_db"

    # StripMag XML feed
    stripmag_feed_url: str = "http://stripmag.ru/datafeed/p5s_full.xml"

    # StripMag cabinet (optional, for future cabinet scraping)
    stripmag_login: str = ""
    stripmag_password: str = ""

    # Ozon Seller API
    ozon_client_id: str = ""
    ozon_api_key: str = ""

    # Sync
    sync_interval_hours: int = 6

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()
