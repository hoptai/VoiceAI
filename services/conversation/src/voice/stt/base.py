"""Base classes for Speech-to-Text providers"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import AsyncIterator, Optional

from pydantic import BaseModel


@dataclass
class TranscriptionResult:
    """Result of a transcription"""
    text: str
    confidence: float
    language_detected: Optional[str] = None
    is_final: bool = True
    duration_ms: Optional[int] = None
    words: list[dict] = field(default_factory=list)  # Word-level timestamps
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class StreamingTranscriptionResult:
    """Result from streaming transcription"""
    text: str
    confidence: float
    is_final: bool
    is_endpoint: bool = False  # End of speech detected
    speech_final: bool = False  # Final result for this utterance
    language_detected: Optional[str] = None
    start_time: float = 0.0  # Start time in seconds
    end_time: float = 0.0  # End time in seconds


class STTConfig(BaseModel):
    """Configuration for STT providers"""
    api_key: str
    model: str = "default"
    language: str = "en-IN"
    sample_rate: int = 16000
    encoding: str = "linear16"
    enable_punctuation: bool = True
    enable_word_timestamps: bool = False
    interim_results: bool = True
    endpointing_ms: int = 300  # Silence detection threshold
    extra_config: dict = {}


class STTProvider(ABC):
    """Abstract base class for Speech-to-Text providers"""

    provider_name: str

    def __init__(self, config: STTConfig):
        self.config = config

    @abstractmethod
    async def transcribe(
        self,
        audio_data: bytes,
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        """
        Transcribe a complete audio file/buffer.

        Args:
            audio_data: Audio bytes (WAV, raw PCM, etc.)
            language: Override language setting

        Returns:
            TranscriptionResult with transcription
        """
        pass

    @abstractmethod
    async def transcribe_stream(
        self,
        audio_stream: AsyncIterator[bytes],
        language: Optional[str] = None,
    ) -> AsyncIterator[StreamingTranscriptionResult]:
        """
        Stream audio and yield transcription results.

        Args:
            audio_stream: Async iterator of audio chunks
            language: Override language setting

        Yields:
            StreamingTranscriptionResult for each result
        """
        pass

    @abstractmethod
    async def start_stream(self, language: Optional[str] = None) -> str:
        """
        Start a streaming session.

        Returns:
            Session ID for the stream
        """
        pass

    @abstractmethod
    async def send_audio(self, session_id: str, audio_chunk: bytes) -> None:
        """Send audio chunk to an active stream"""
        pass

    @abstractmethod
    async def get_result(self, session_id: str) -> Optional[StreamingTranscriptionResult]:
        """Get next result from stream (non-blocking)"""
        pass

    @abstractmethod
    async def end_stream(self, session_id: str) -> Optional[TranscriptionResult]:
        """End stream and get final result"""
        pass

    def _map_language(self, language: str) -> str:
        """Map language code to provider-specific format"""
        return language
