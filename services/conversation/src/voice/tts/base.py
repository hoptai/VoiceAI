"""Base classes for Text-to-Speech providers"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import AsyncIterator, Optional

from pydantic import BaseModel


@dataclass
class SynthesisResult:
    """Result of TTS synthesis"""
    audio_data: bytes
    duration_ms: int
    sample_rate: int
    format: str = "pcm"  # 'pcm', 'mp3', 'wav'
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class Voice:
    """Voice configuration"""
    voice_id: str
    name: str
    language: str
    gender: str = "neutral"
    description: Optional[str] = None


class TTSConfig(BaseModel):
    """Configuration for TTS providers"""
    api_key: str
    voice_id: str = "default"
    language: str = "en-IN"
    sample_rate: int = 16000
    output_format: str = "pcm_16000"  # Provider-specific format
    speed: float = 1.0
    stability: float = 0.5  # For ElevenLabs
    similarity_boost: float = 0.75  # For ElevenLabs
    extra_config: dict = {}


class TTSProvider(ABC):
    """Abstract base class for Text-to-Speech providers"""

    provider_name: str

    def __init__(self, config: TTSConfig):
        self.config = config

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: Optional[str] = None,
    ) -> SynthesisResult:
        """
        Synthesize text to speech.

        Args:
            text: Text to synthesize
            voice_id: Override voice setting
            language: Override language setting

        Returns:
            SynthesisResult with audio data
        """
        pass

    @abstractmethod
    async def synthesize_stream(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: Optional[str] = None,
    ) -> AsyncIterator[bytes]:
        """
        Stream synthesized audio chunks for low latency.

        Args:
            text: Text to synthesize
            voice_id: Override voice setting
            language: Override language setting

        Yields:
            Audio chunks as bytes
        """
        pass

    @abstractmethod
    def get_available_voices(self, language: Optional[str] = None) -> list[Voice]:
        """
        Get available voices.

        Args:
            language: Filter by language

        Returns:
            List of available Voice objects
        """
        pass

    def _select_voice(self, language: str) -> str:
        """Select appropriate voice for language"""
        return self.config.voice_id
