"""ElevenLabs Text-to-Speech provider"""
import logging
from typing import AsyncIterator, Optional

import aiohttp

from .base import TTSProvider, TTSConfig, SynthesisResult, Voice

logger = logging.getLogger(__name__)


class ElevenLabsTTSProvider(TTSProvider):
    """
    ElevenLabs TTS provider - high quality, low latency.

    Best for English voices with natural prosody.
    """

    provider_name = "elevenlabs"

    BASE_URL = "https://api.elevenlabs.io/v1"

    # Default voices for Indian English
    DEFAULT_VOICES = {
        "en-IN": "pNInz6obpgDQGcFmaJgB",  # Adam - clear, professional
        "hi-IN": "pNInz6obpgDQGcFmaJgB",  # Use same for now
        "hinglish": "pNInz6obpgDQGcFmaJgB",
    }

    def __init__(self, config: TTSConfig):
        super().__init__(config)
        self.api_key = config.api_key
        self.model = config.extra_config.get("model", "eleven_turbo_v2_5")

    async def synthesize(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: Optional[str] = None,
    ) -> SynthesisResult:
        """Synthesize text to speech"""
        try:
            voice = voice_id or self._select_voice(language or self.config.language)

            url = f"{self.BASE_URL}/text-to-speech/{voice}"

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    headers={
                        "xi-api-key": self.api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "text": text,
                        "model_id": self.model,
                        "voice_settings": {
                            "stability": self.config.stability,
                            "similarity_boost": self.config.similarity_boost,
                        },
                    },
                    params={
                        "output_format": self.config.output_format,
                    },
                ) as response:
                    if response.status == 200:
                        audio_data = await response.read()

                        # Estimate duration (rough calculation)
                        # PCM 16kHz mono = 32000 bytes per second
                        duration_ms = int(len(audio_data) / 32 * 1000 / 1000)

                        return SynthesisResult(
                            audio_data=audio_data,
                            duration_ms=duration_ms,
                            sample_rate=self.config.sample_rate,
                            format="pcm",
                        )
                    else:
                        error = await response.text()
                        logger.error(f"ElevenLabs synthesis failed: {response.status} - {error}")

                        return SynthesisResult(
                            audio_data=b"",
                            duration_ms=0,
                            sample_rate=self.config.sample_rate,
                        )

        except Exception as e:
            logger.error(f"ElevenLabs synthesis error: {e}")
            return SynthesisResult(
                audio_data=b"",
                duration_ms=0,
                sample_rate=self.config.sample_rate,
            )

    async def synthesize_stream(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: Optional[str] = None,
    ) -> AsyncIterator[bytes]:
        """Stream synthesized audio chunks for low latency"""
        try:
            voice = voice_id or self._select_voice(language or self.config.language)

            url = f"{self.BASE_URL}/text-to-speech/{voice}/stream"

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    headers={
                        "xi-api-key": self.api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "text": text,
                        "model_id": self.model,
                        "voice_settings": {
                            "stability": self.config.stability,
                            "similarity_boost": self.config.similarity_boost,
                        },
                    },
                    params={
                        "output_format": self.config.output_format,
                    },
                ) as response:
                    if response.status == 200:
                        async for chunk in response.content.iter_chunked(1024):
                            yield chunk
                    else:
                        error = await response.text()
                        logger.error(f"ElevenLabs stream failed: {response.status} - {error}")

        except Exception as e:
            logger.error(f"ElevenLabs streaming error: {e}")

    def get_available_voices(self, language: Optional[str] = None) -> list[Voice]:
        """Get available voices"""
        # ElevenLabs voices suitable for Indian market
        voices = [
            Voice(
                voice_id="pNInz6obpgDQGcFmaJgB",
                name="Adam",
                language="en-IN",
                gender="male",
                description="Clear, professional male voice",
            ),
            Voice(
                voice_id="EXAVITQu4vr4xnSDxMaL",
                name="Bella",
                language="en-IN",
                gender="female",
                description="Warm, friendly female voice",
            ),
            Voice(
                voice_id="ErXwobaYiN019PkySvjV",
                name="Antoni",
                language="en-IN",
                gender="male",
                description="Calm, reassuring male voice",
            ),
            Voice(
                voice_id="MF3mGyEYCl7XYWbV9V6O",
                name="Elli",
                language="en-IN",
                gender="female",
                description="Young, energetic female voice",
            ),
        ]

        if language:
            voices = [v for v in voices if v.language == language or language in ("en-IN", "hinglish")]

        return voices

    def _select_voice(self, language: str) -> str:
        """Select appropriate voice for language"""
        if self.config.voice_id != "default":
            return self.config.voice_id

        return self.DEFAULT_VOICES.get(language, self.DEFAULT_VOICES["en-IN"])
