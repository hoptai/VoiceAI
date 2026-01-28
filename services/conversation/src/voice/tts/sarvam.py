"""Sarvam AI Text-to-Speech provider for Indian languages"""
import logging
from typing import AsyncIterator, Optional

import aiohttp

from .base import TTSProvider, TTSConfig, SynthesisResult, Voice

logger = logging.getLogger(__name__)


class SarvamTTSProvider(TTSProvider):
    """
    Sarvam AI TTS provider - native Indian language voices.

    Best for Hindi, Hinglish, and natural Indian English pronunciation.
    """

    provider_name = "sarvam"

    BASE_URL = "https://api.sarvam.ai/v1"

    # Sarvam voice IDs
    VOICES = {
        "en-IN": {
            "female": "meera",
            "male": "arvind",
        },
        "hi-IN": {
            "female": "meera",
            "male": "arvind",
        },
    }

    def __init__(self, config: TTSConfig):
        super().__init__(config)
        self.api_key = config.api_key
        self.model = config.extra_config.get("model", "bulbul-v2")

    async def synthesize(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: Optional[str] = None,
    ) -> SynthesisResult:
        """Synthesize text to speech"""
        try:
            lang = language or self.config.language
            voice = voice_id or self._select_voice(lang)

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.BASE_URL}/text-to-speech",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "text": text,
                        "model": self.model,
                        "voice": voice,
                        "language_code": lang,
                        "sample_rate": self.config.sample_rate,
                        "output_format": "pcm",
                    },
                ) as response:
                    if response.status == 200:
                        audio_data = await response.read()

                        # Estimate duration
                        duration_ms = int(len(audio_data) / (self.config.sample_rate * 2) * 1000)

                        return SynthesisResult(
                            audio_data=audio_data,
                            duration_ms=duration_ms,
                            sample_rate=self.config.sample_rate,
                            format="pcm",
                        )
                    else:
                        error = await response.text()
                        logger.error(f"Sarvam synthesis failed: {response.status} - {error}")

                        return SynthesisResult(
                            audio_data=b"",
                            duration_ms=0,
                            sample_rate=self.config.sample_rate,
                        )

        except Exception as e:
            logger.error(f"Sarvam synthesis error: {e}")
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
        """Stream synthesized audio chunks"""
        try:
            lang = language or self.config.language
            voice = voice_id or self._select_voice(lang)

            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(
                    f"wss://api.sarvam.ai/v1/text-to-speech/streaming",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                ) as ws:
                    # Send synthesis request
                    await ws.send_json({
                        "model": self.model,
                        "text": text,
                        "voice": voice,
                        "language_code": lang,
                        "sample_rate": self.config.sample_rate,
                        "output_format": "pcm",
                    })

                    # Receive audio chunks
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            yield msg.data
                        elif msg.type == aiohttp.WSMsgType.TEXT:
                            import json
                            data = json.loads(msg.data)
                            if data.get("status") == "complete":
                                break
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            logger.error(f"Sarvam WS error: {ws.exception()}")
                            break

        except Exception as e:
            logger.error(f"Sarvam streaming error: {e}")

    def get_available_voices(self, language: Optional[str] = None) -> list[Voice]:
        """Get available Sarvam voices"""
        voices = [
            Voice(
                voice_id="meera",
                name="Meera",
                language="en-IN",
                gender="female",
                description="Professional female voice for Indian English and Hindi",
            ),
            Voice(
                voice_id="arvind",
                name="Arvind",
                language="en-IN",
                gender="male",
                description="Professional male voice for Indian English and Hindi",
            ),
            Voice(
                voice_id="meera",
                name="Meera (Hindi)",
                language="hi-IN",
                gender="female",
                description="Natural Hindi female voice",
            ),
            Voice(
                voice_id="arvind",
                name="Arvind (Hindi)",
                language="hi-IN",
                gender="male",
                description="Natural Hindi male voice",
            ),
        ]

        if language:
            voices = [v for v in voices if v.language == language]

        return voices

    def _select_voice(self, language: str) -> str:
        """Select appropriate voice for language"""
        if self.config.voice_id != "default":
            return self.config.voice_id

        # Default to female voice for professional tone
        lang_voices = self.VOICES.get(language, self.VOICES.get("en-IN", {}))
        gender = self.config.extra_config.get("gender", "female")

        return lang_voices.get(gender, "meera")
