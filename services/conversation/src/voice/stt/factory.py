"""Factory for creating STT providers"""
import logging
from typing import Dict, Optional, Type

from shared.config import get_settings

from .base import STTProvider, STTConfig
from .deepgram import DeepgramSTTProvider
from .sarvam import SarvamSTTProvider

logger = logging.getLogger(__name__)


class STTProviderFactory:
    """Factory for creating STT provider instances"""

    _providers: Dict[str, Type[STTProvider]] = {
        "deepgram": DeepgramSTTProvider,
        "sarvam": SarvamSTTProvider,
    }

    _instances: Dict[str, STTProvider] = {}

    @classmethod
    def register(cls, name: str, provider_class: Type[STTProvider]) -> None:
        """Register a new provider type"""
        cls._providers[name] = provider_class

    @classmethod
    def create(
        cls,
        provider_name: str,
        config: Optional[STTConfig] = None,
    ) -> STTProvider:
        """
        Create an STT provider instance.

        Args:
            provider_name: Name of the provider ('deepgram', 'sarvam')
            config: Optional provider config. If not provided, uses settings.

        Returns:
            STTProvider instance
        """
        if provider_name not in cls._providers:
            raise ValueError(f"Unknown STT provider: {provider_name}")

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

        logger.info(f"Created {provider_name} STT provider")
        return provider

    @classmethod
    def _build_config_from_settings(cls, provider_name: str) -> STTConfig:
        """Build provider config from application settings"""
        settings = get_settings()

        if provider_name == "deepgram":
            if not settings.deepgram_api_key:
                raise ValueError("Deepgram API key not configured")

            return STTConfig(
                api_key=settings.deepgram_api_key.get_secret_value(),
                model=settings.deepgram_model,
                language="en-IN",
            )

        elif provider_name == "sarvam":
            if not settings.sarvam_api_key:
                raise ValueError("Sarvam API key not configured")

            return STTConfig(
                api_key=settings.sarvam_api_key.get_secret_value(),
                model="saaras",
                language="en-IN",
            )

        else:
            raise ValueError(f"No settings available for STT provider: {provider_name}")

    @classmethod
    def get_available_providers(cls) -> list[str]:
        """Get list of registered provider names"""
        return list(cls._providers.keys())

    @classmethod
    def clear_cache(cls) -> None:
        """Clear cached provider instances"""
        cls._instances.clear()


def get_stt_provider(
    provider_name: Optional[str] = None,
    language: str = "en-IN",
) -> STTProvider:
    """
    Get an STT provider instance.

    Automatically selects the best provider based on language:
    - English (en-IN): Deepgram (better accuracy)
    - Hindi (hi-IN): Sarvam (native support)
    - Hinglish: Sarvam (better code-switching)

    Args:
        provider_name: Explicit provider name, or None for auto-select
        language: Language for auto-selection

    Returns:
        STTProvider instance
    """
    if provider_name is None:
        # Auto-select based on language
        settings = get_settings()

        if language in ("hi-IN", "hinglish"):
            # Prefer Sarvam for Hindi/Hinglish
            if settings.sarvam_api_key:
                provider_name = "sarvam"
            elif settings.deepgram_api_key:
                provider_name = "deepgram"
        else:
            # Prefer Deepgram for English
            if settings.deepgram_api_key:
                provider_name = "deepgram"
            elif settings.sarvam_api_key:
                provider_name = "sarvam"

        if provider_name is None:
            raise ValueError("No STT provider configured")

    return STTProviderFactory.create(provider_name)
