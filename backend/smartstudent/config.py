from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SS_", env_file=".env", env_file_encoding="utf-8-sig", extra="ignore"
    )
    app_token: SecretStr
    data_dir: Path = Path("data")
    local_llm_url: str = "http://127.0.0.1:8081/v1"
    local_model: str = "qwen3-4b"
    jazz_interface: str = ""
    chat_whisper: bool = False
    stt_url: str = "ws://127.0.0.1:9090"
    stt_model: str = "large-v3-turbo"
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_models: list[str] = ["google/gemma-4-26b-a4b-it:free", "google/gemma-4-31b-it:free"]
    searxng_url: str = "http://127.0.0.1:8082"
    embeddings_enabled: bool = True
    ocr_enabled: bool = True
    prepare_interval: float = 20
    max_upload_bytes: int = 40 * 1024 * 1024
    max_document_pages: int = 300
    lan_enabled: bool = False
    active_course_id: str = ""

    @field_validator("app_token")
    @classmethod
    def token_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32 or value.get_secret_value().startswith("replace-"):
            raise ValueError("Set SS_APP_TOKEN to a random token of at least 32 characters")
        return value

    @field_validator("openrouter_models")
    @classmethod
    def free_only(cls, values: list[str]) -> list[str]:
        if not values or any(not v.endswith(":free") or ":online" in v for v in values):
            raise ValueError("Only explicit :free models are permitted")
        return values
