"""Provider cost configurations"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict


@dataclass
class ProviderCostConfig:
    """Cost configuration for a service provider"""
    provider: str
    service_type: str
    unit: str
    cost_per_unit: Decimal
    currency: str = "USD"


# Telephony costs (per minute)
TELEPHONY_COSTS: Dict[str, ProviderCostConfig] = {
    "twilio_outbound_us": ProviderCostConfig(
        provider="twilio",
        service_type="telephony",
        unit="minutes",
        cost_per_unit=Decimal("0.014"),
    ),
    "twilio_outbound_india": ProviderCostConfig(
        provider="twilio",
        service_type="telephony",
        unit="minutes",
        cost_per_unit=Decimal("0.0275"),
    ),
    "exotel_outbound": ProviderCostConfig(
        provider="exotel",
        service_type="telephony",
        unit="minutes",
        cost_per_unit=Decimal("0.60"),
        currency="INR",
    ),
}

# STT costs (per minute of audio)
STT_COSTS: Dict[str, ProviderCostConfig] = {
    "deepgram_nova2": ProviderCostConfig(
        provider="deepgram",
        service_type="stt",
        unit="minutes",
        cost_per_unit=Decimal("0.0043"),  # Nova-2
    ),
    "deepgram_nova2_streaming": ProviderCostConfig(
        provider="deepgram",
        service_type="stt",
        unit="minutes",
        cost_per_unit=Decimal("0.0059"),  # Nova-2 streaming
    ),
    "sarvam_stt": ProviderCostConfig(
        provider="sarvam",
        service_type="stt",
        unit="minutes",
        cost_per_unit=Decimal("0.50"),
        currency="INR",
    ),
    "whisper_api": ProviderCostConfig(
        provider="openai",
        service_type="stt",
        unit="minutes",
        cost_per_unit=Decimal("0.006"),
    ),
}

# TTS costs (per character)
TTS_COSTS: Dict[str, ProviderCostConfig] = {
    "elevenlabs_turbo": ProviderCostConfig(
        provider="elevenlabs",
        service_type="tts",
        unit="characters",
        cost_per_unit=Decimal("0.00003"),  # ~$30 per 1M chars
    ),
    "elevenlabs_multilingual": ProviderCostConfig(
        provider="elevenlabs",
        service_type="tts",
        unit="characters",
        cost_per_unit=Decimal("0.00018"),  # ~$180 per 1M chars
    ),
    "sarvam_tts": ProviderCostConfig(
        provider="sarvam",
        service_type="tts",
        unit="characters",
        cost_per_unit=Decimal("0.0002"),
        currency="INR",
    ),
}

# LLM costs (per 1K tokens)
LLM_COSTS: Dict[str, ProviderCostConfig] = {
    "gpt4o_input": ProviderCostConfig(
        provider="openai",
        service_type="llm",
        unit="tokens",
        cost_per_unit=Decimal("0.0025"),  # $2.50 per 1M input
    ),
    "gpt4o_output": ProviderCostConfig(
        provider="openai",
        service_type="llm",
        unit="tokens",
        cost_per_unit=Decimal("0.01"),  # $10 per 1M output
    ),
    "gpt4o_mini_input": ProviderCostConfig(
        provider="openai",
        service_type="llm",
        unit="tokens",
        cost_per_unit=Decimal("0.00015"),  # $0.15 per 1M input
    ),
    "gpt4o_mini_output": ProviderCostConfig(
        provider="openai",
        service_type="llm",
        unit="tokens",
        cost_per_unit=Decimal("0.0006"),  # $0.60 per 1M output
    ),
}

# V2V costs (per minute)
V2V_COSTS: Dict[str, ProviderCostConfig] = {
    "ultravox": ProviderCostConfig(
        provider="ultravox",
        service_type="v2v",
        unit="minutes",
        cost_per_unit=Decimal("0.05"),  # Estimated
    ),
    "gpt4o_realtime": ProviderCostConfig(
        provider="openai",
        service_type="v2v",
        unit="minutes",
        cost_per_unit=Decimal("0.10"),  # Estimated based on audio token rates
    ),
}


def get_cost_config(provider_key: str) -> ProviderCostConfig:
    """Get cost config by provider key"""
    all_costs = {
        **TELEPHONY_COSTS,
        **STT_COSTS,
        **TTS_COSTS,
        **LLM_COSTS,
        **V2V_COSTS,
    }
    if provider_key not in all_costs:
        raise ValueError(f"Unknown provider key: {provider_key}")
    return all_costs[provider_key]


def get_all_providers() -> Dict[str, ProviderCostConfig]:
    """Get all provider cost configurations"""
    return {
        **TELEPHONY_COSTS,
        **STT_COSTS,
        **TTS_COSTS,
        **LLM_COSTS,
        **V2V_COSTS,
    }
