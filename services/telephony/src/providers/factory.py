"""Factory for creating telephony providers"""
import logging
from typing import Dict, Optional, Type

from shared.config import get_settings

from .base import TelephonyProvider, ProviderConfig
from .twilio import TwilioProvider
from .exotel import ExotelProvider

logger = logging.getLogger(__name__)


class TelephonyProviderFactory:
    """Factory for creating telephony provider instances"""

    _providers: Dict[str, Type[TelephonyProvider]] = {
        "twilio": TwilioProvider,
        "exotel": ExotelProvider,
    }

    _instances: Dict[str, TelephonyProvider] = {}

    @classmethod
    def register(cls, name: str, provider_class: Type[TelephonyProvider]) -> None:
        """Register a new provider type"""
        cls._providers[name] = provider_class

    @classmethod
    def create(cls, provider_name: str, config: Optional[ProviderConfig] = None) -> TelephonyProvider:
        """
        Create a telephony provider instance.

        Args:
            provider_name: Name of the provider ('twilio', 'exotel')
            config: Optional provider config. If not provided, uses settings.

        Returns:
            TelephonyProvider instance

        Raises:
            ValueError: If provider is not registered or not configured
        """
        if provider_name not in cls._providers:
            raise ValueError(f"Unknown telephony provider: {provider_name}")

        # Use cached instance if available
        if provider_name in cls._instances and config is None:
            return cls._instances[provider_name]

        # Build config from settings if not provided
        if config is None:
            config = cls._build_config_from_settings(provider_name)

        # Create provider instance
        provider_class = cls._providers[provider_name]
        provider = provider_class(config)

        # Cache the instance
        cls._instances[provider_name] = provider

        logger.info(f"Created {provider_name} telephony provider")
        return provider

    @classmethod
    def _build_config_from_settings(cls, provider_name: str) -> ProviderConfig:
        """Build provider config from application settings"""
        settings = get_settings()

        if provider_name == "twilio":
            if not settings.twilio_account_sid or not settings.twilio_auth_token:
                raise ValueError("Twilio credentials not configured")

            return ProviderConfig(
                provider_name="twilio",
                api_key=settings.twilio_auth_token.get_secret_value(),
                account_sid=settings.twilio_account_sid,
                from_number=settings.twilio_phone_number,
                webhook_base_url=settings.base_url,
                extra_config={},
            )

        elif provider_name == "exotel":
            if not settings.exotel_api_key or not settings.exotel_api_token:
                raise ValueError("Exotel credentials not configured")

            return ProviderConfig(
                provider_name="exotel",
                api_key=settings.exotel_api_key,
                api_secret=settings.exotel_api_token.get_secret_value(),
                account_sid=settings.exotel_account_sid,
                from_number=settings.exotel_caller_id,
                webhook_base_url=settings.base_url,
                extra_config={
                    "subdomain": settings.exotel_subdomain,
                },
            )

        else:
            raise ValueError(f"No settings available for provider: {provider_name}")

    @classmethod
    def get_available_providers(cls) -> list[str]:
        """Get list of registered provider names"""
        return list(cls._providers.keys())

    @classmethod
    def clear_cache(cls) -> None:
        """Clear cached provider instances"""
        cls._instances.clear()


def get_telephony_provider(provider_name: Optional[str] = None) -> TelephonyProvider:
    """
    Get a telephony provider instance.

    Args:
        provider_name: Provider name. If None, uses default based on settings.

    Returns:
        TelephonyProvider instance
    """
    if provider_name is None:
        # Default to Exotel for Indian market, fallback to Twilio
        settings = get_settings()
        if settings.exotel_api_key:
            provider_name = "exotel"
        elif settings.twilio_account_sid:
            provider_name = "twilio"
        else:
            raise ValueError("No telephony provider configured")

    return TelephonyProviderFactory.create(provider_name)
