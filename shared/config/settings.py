"""Application settings using Pydantic Settings"""
from functools import lru_cache
from typing import Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "VoiceAI Platform"
    app_version: str = "0.1.0"
    environment: str = Field(default="development", alias="ENVIRONMENT")
    debug: bool = Field(default=True, alias="DEBUG")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Server
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8080, alias="PORT")
    base_url: str = Field(default="http://localhost:8080", alias="BASE_URL")

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://voiceai:voiceai_dev_password@localhost:5432/voiceai",
        alias="DATABASE_URL",
    )
    database_pool_size: int = Field(default=20, alias="DATABASE_POOL_SIZE")
    database_max_overflow: int = Field(default=10, alias="DATABASE_MAX_OVERFLOW")

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # ChromaDB
    chroma_host: str = Field(default="localhost", alias="CHROMA_HOST")
    chroma_port: int = Field(default=8000, alias="CHROMA_PORT")

    # OpenAI
    openai_api_key: Optional[SecretStr] = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o", alias="OPENAI_MODEL")
    openai_intent_model: str = Field(default="gpt-4o-mini", alias="OPENAI_INTENT_MODEL")

    # Deepgram (STT)
    deepgram_api_key: Optional[SecretStr] = Field(default=None, alias="DEEPGRAM_API_KEY")
    deepgram_model: str = Field(default="nova-2", alias="DEEPGRAM_MODEL")

    # ElevenLabs (TTS)
    elevenlabs_api_key: Optional[SecretStr] = Field(default=None, alias="ELEVENLABS_API_KEY")
    elevenlabs_voice_id: str = Field(default="pNInz6obpgDQGcFmaJgB", alias="ELEVENLABS_VOICE_ID")

    # Sarvam AI (Indian languages)
    sarvam_api_key: Optional[SecretStr] = Field(default=None, alias="SARVAM_API_KEY")

    # Twilio
    twilio_account_sid: Optional[str] = Field(default=None, alias="TWILIO_ACCOUNT_SID")
    twilio_auth_token: Optional[SecretStr] = Field(default=None, alias="TWILIO_AUTH_TOKEN")
    twilio_phone_number: Optional[str] = Field(default=None, alias="TWILIO_PHONE_NUMBER")

    # Exotel
    exotel_api_key: Optional[str] = Field(default=None, alias="EXOTEL_API_KEY")
    exotel_api_token: Optional[SecretStr] = Field(default=None, alias="EXOTEL_API_TOKEN")
    exotel_account_sid: Optional[str] = Field(default=None, alias="EXOTEL_ACCOUNT_SID")
    exotel_subdomain: str = Field(default="api", alias="EXOTEL_SUBDOMAIN")
    exotel_caller_id: Optional[str] = Field(default=None, alias="EXOTEL_CALLER_ID")

    # Ultravox (V2V)
    ultravox_api_key: Optional[SecretStr] = Field(default=None, alias="ULTRAVOX_API_KEY")

    # GCP
    gcp_project_id: Optional[str] = Field(default=None, alias="GCP_PROJECT_ID")
    gcp_region: str = Field(default="asia-south1", alias="GCP_REGION")
    gcp_storage_bucket: Optional[str] = Field(default=None, alias="GCP_STORAGE_BUCKET")

    # Call Configuration
    max_call_duration_seconds: int = Field(default=180, alias="MAX_CALL_DURATION_SECONDS")
    max_response_latency_ms: int = Field(default=1500, alias="MAX_RESPONSE_LATENCY_MS")
    confidence_threshold: float = Field(default=0.6, alias="CONFIDENCE_THRESHOLD")

    # Retry Configuration
    max_call_attempts: int = Field(default=3, alias="MAX_CALL_ATTEMPTS")
    retry_delay_minutes: int = Field(default=60, alias="RETRY_DELAY_MINUTES")

    # Escalation
    escalation_phone_number: Optional[str] = Field(default=None, alias="ESCALATION_PHONE_NUMBER")

    # Encryption
    encryption_key: Optional[SecretStr] = Field(default=None, alias="ENCRYPTION_KEY")

    @property
    def websocket_base_url(self) -> str:
        """Get WebSocket base URL from HTTP base URL"""
        return self.base_url.replace("http://", "ws://").replace("https://", "wss://")


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance"""
    return Settings()
