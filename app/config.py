from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Tìm Rạp (CineRadar VN) API"
    app_version: str = "1.1.0"
    database_path: str = "./data/timrap.db"
    scrape_interval_minutes: int = 20
    seat_cache_ttl_seconds: int = 45
    enable_live_scraping: bool = True
    enable_browser_scraping: bool = True
    timezone: str = "Asia/Ho_Chi_Minh"
    sync_api_key: str = ""
    cors_origins: str = "*"
    http_timeout_seconds: float = 15.0
    browser_timeout_ms: int = 30000
    browser_settle_ms: int = 3000

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
