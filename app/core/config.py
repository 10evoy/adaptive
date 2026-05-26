from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = Field(
        default="postgresql://user:password@localhost:5432/adaptive_learning",
        description="PostgreSQL connection string"
    )

    # YandexGPT API
    YANDEX_API_KEY: str = Field(default="", description="Yandex Cloud API key")
    YANDEX_FOLDER_ID: str = Field(default="", description="Yandex Cloud folder ID")
    YANDEX_GPT_MODEL: str = Field(default="yandexgpt-lite", description="YandexGPT model name")

    # App settings
    SECRET_KEY: str = Field(default="changeme", description="Secret key for encryption")
    DEBUG: bool = Field(default=True)

    # AI settings
    AI_CONFIDENCE_THRESHOLD: float = Field(
        default=0.8,
        description="Minimum confidence for auto-approval of AI results"
    )

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
