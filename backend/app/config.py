from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    twelvedata_api_key: str = ""
    sec_user_agent: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""  # used for the chat only when no Anthropic key is set (free tier)
    gemini_model: str = "gemini-3.5-flash"
    database_url: str = "postgresql+psycopg://localhost/marketmind"
    log_level: str = "INFO"
    # daily email alerts: any SMTP service works (Gmail with an app password, Brevo, Resend...). Empty host = off.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    app_url: str = "http://localhost:3000"  # links in emails
    email_hour_utc: int = 1  # send on the first hourly run at or after this hour (US close data is in by then)
    auth_required: bool = True  # false only for tests and local scripts


@lru_cache
def get_settings() -> Settings:
    return Settings()
