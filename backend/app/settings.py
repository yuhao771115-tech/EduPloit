from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        extra="ignore",
    )

    postgres_user: str = "eduploit"
    postgres_password: SecretStr | None = None
    postgres_db: str = "eduploit"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    redis_url: str = "redis://127.0.0.1:6379/0"

    dashscope_api_key: SecretStr | None = None
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_chat_model: str = "qwen-plus"
    dashscope_vision_model: str = "qwen3-vl-plus"
    dashscope_asr_model: str = "qwen3-asr-flash"
    dashscope_ocr_model: str = "qwen3.5-ocr"
    dashscope_embedding_model: str = "text-embedding-v4"
    dashscope_embedding_dimensions: int = 1024
    dashscope_media_base_url: str | None = None
    dashscope_image_model: str = "wan2.6-t2i"
    dashscope_video_model: str = "wan2.6-t2v"
    dashscope_tts_model: str = "qwen3-tts-flash"
    media_storage_dir: Path = Path(__file__).resolve().parents[2] / ".tools" / "generated-media"
    lesson_video_dir: Path = Path(__file__).resolve().parents[2] / ".tools" / "lesson-videos"
    lesson_video_ffmpeg: str = "ffmpeg"
    lesson_video_font: Path | None = None
    resume_font: Path | None = None
    presentation_template_dir: Path = Path(__file__).resolve().parents[2] / ".tools" / "presentation-template-library"

    @property
    def database_url(self) -> URL:
        if not self.postgres_password:
            raise RuntimeError("Set POSTGRES_PASSWORD before using the database.")
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
