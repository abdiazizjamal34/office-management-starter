from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    company_name: str = "My Private Company"
    company_slug: str = "my-private-company"
    default_currency: str = "ETB"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    telegram_linking_secret: str | None = None
    telegram_bot_token: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()

if len(settings.jwt_secret) < 32:
    raise RuntimeError("JWT_SECRET must contain at least 32 characters.")
if settings.default_currency != "ETB":
    raise RuntimeError("This initial release is configured for ETB only.")
