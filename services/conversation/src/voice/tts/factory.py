"""Factory for creating TTS providers"""
import logging
from typing import Dict, Optional, Type

from shared.config import get_settings

from .base import TTSProvider, TTSConfig
from .elevenlabs import ElevenLabsTTSProvider
from .sarvam import SarvamTTSProvider

logger = logging.getLogger(__name__)


class TTSProviderFactory:
    """Factory for creating TTS provider instances"""

    _providers: Dict[str, Type[TTSProvider]] = {
        "elevenlabs": ElevenLabsTTSProvider,
        "sarvam": SarvamTTSProvider,
    }

    _instances: Dict[str, TTSProvider] = {}

    @classmethod
    def register(cls, name: str, provider_class: Type[TTSProvider]) -> None:
        """Register a new provider type"""
        cls._providers[name] = provider_class

    @classmethod
    def create(
        cls,
        provider_name: str,
        config: Optional[TTSConfig] = None,
    ) -> TTSProvider:
        """
        Create a TTS provider instance.

        Args:
            provider_name: Name of the provider ('elevenlabs', 'sarvam')
            config: Optional provider config. If not provided, uses settings.

        Returns:
            TTSProvider instance
        """
        if provider_name not in cls._providers:
            raise ValueError(f"Unknown TTS provider: {provider_name}")

        # Use cached instance if available
        cache_key = f"{provider_name}_{config.language if config else 'default'}"
        if cache_key in cls._instances and config is None:
            return cls._instances[cache_key]

        # Build config from settings if not provided
        if config is None:
            config = cls._build_config_from_settings(provider_name)

        # Create provider instance
        provider_class = cls._providers[provider_name]
        provider = provider_class(config)

        # Cache the instance
        cls._instances[cache_key] = provider

        logger.info(f"Created {provider_name} TTS provider")
        return provider

    @classmethod
    def _build_config_from_settings(cls, provider_name: str) -> TTSConfig:
        """Build provider config from application settings"""
        settings = get_settings()

        if provider_name == "elevenlabs":
            if not settings.elevenlabs_api_key:
                raise ValueError("ElevenLabs API key not configured")

            return TTSConfig(
                api_key=settings.elevenlabs_api_key.get_secret_value(),
                voice_id=settings.elevenlabs_voice_id,
                language="en-IN",
                output_format="pcm_16000",
            )

        elif provider_name == "sarvam":
            if not settings.sarvam_api_key:
                raise ValueError("Sarvam API key not configured")

            return TTSConfig(
                api_key=settings.sarvam_api_key.get_secret_value(),
                voice_id="meera",
                language="en-IN",
            )

        else:
            raise ValueError(f"No settings available for TTS provider: {provider_name}")

    @classmethod
    def get_available_providers(cls) -> list[str]:
        """Get list of registered provider names"""
        return list(cls._providers.keys())

    @classmethod
    def clear_cache(cls) -> None:
        """Clear cached provider instances"""
        cls._instances.clear()


def get_tts_provider(
    provider_name: Optional[str] = None,
    language: str = "en-IN",
) -> TTSProvider:
    """
    Get a TTS provider instance.

    Automatically selects the best provider based on language:
    - English (en-IN): ElevenLabs (higher quality)
    - Hindi (hi-IN): Sarvam (native pronunciation)
    - Hinglish: Sarvam (better code-mixing)

    Args:
        provider_name: Explicit provider name, or None for auto-select
        language: Language for auto-selection

    Returns:
        TTSProvider instance
    """
    if provider_name is None:
        # Auto-select based on language
        settings = get_settings()

        if language in ("hi-IN", "hinglish"):
            # Prefer Sarvam for Hindi/Hinglish
            if settings.sarvam_api_key:
                provider_name = "sarvam"
            elif settings.elevenlabs_api_key:
                provider_name = "elevenlabs"
        else:
            # Prefer ElevenLabs for English
            if settings.elevenlabs_api_key:
                provider_name = "elevenlabs"
            elif settings.sarvam_api_key:
                provider_name = "sarvam"

        if provider_name is None:
            raise ValueError("No TTS provider configured")

    return TTSProviderFactory.create(provider_name)
