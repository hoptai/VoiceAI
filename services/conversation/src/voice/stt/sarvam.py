"""Sarvam AI Speech-to-Text provider for Indian languages"""
import asyncio
import json
import logging
from typing import AsyncIterator, Optional
from uuid import uuid4

import aiohttp

from .base import (
    STTProvider,
    STTConfig,
    TranscriptionResult,
    StreamingTranscriptionResult,
)

logger = logging.getLogger(__name__)


class SarvamSTTProvider(STTProvider):
    """
    Sarvam AI STT provider - optimized for Indian languages.

    Excellent for Hindi, Hinglish, and Indian-accented English.
    """

    provider_name = "sarvam"

    BASE_URL = "https://api.sarvam.ai/v1"
    WS_URL = "wss://api.sarvam.ai/v1/speech-to-text/streaming"

    # Language mapping
    LANGUAGE_MAP = {
        "en-IN": "en-IN",
        "hi-IN": "hi-IN",
        "hinglish": "hi-IN",  # Sarvam handles code-mixing well
    }

    def __init__(self, config: STTConfig):
        super().__init__(config)
        self.api_key = config.api_key
        self.model = config.model if config.model != "default" else "saaras"

        # Active streaming sessions
        self._sessions: dict[str, dict] = {}

    async def transcribe(
        self,
        audio_data: bytes,
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        """Transcribe complete audio using Sarvam API"""
        try:
            lang = self._map_language(language or self.config.language)

            async with aiohttp.ClientSession() as session:
                # Sarvam expects multipart form data
                form = aiohttp.FormData()
                form.add_field(
                    "file",
                    audio_data,
                    filename="audio.wav",
                    content_type="audio/wav",
                )
                form.add_field("model", self.model)
                form.add_field("language_code", lang)

                async with session.post(
                    f"{self.BASE_URL}/speech-to-text",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    data=form,
                ) as response:
                    if response.status == 200:
                        data = await response.json()

                        return TranscriptionResult(
                            text=data.get("transcript", ""),
                            confidence=data.get("confidence", 0.9),
                            language_detected=data.get("language_code", lang),
                            is_final=True,
                        )
                    else:
                        error = await response.text()
                        logger.error(f"Sarvam transcription failed: {response.status} - {error}")

                        return TranscriptionResult(
                            text="",
                            confidence=0.0,
                            is_final=True,
                        )

        except Exception as e:
            logger.error(f"Sarvam transcription error: {e}")
            return TranscriptionResult(
                text="",
                confidence=0.0,
                is_final=True,
            )

    async def transcribe_stream(
        self,
        audio_stream: AsyncIterator[bytes],
        language: Optional[str] = None,
    ) -> AsyncIterator[StreamingTranscriptionResult]:
        """Stream audio and yield transcription results"""
        lang = self._map_language(language or self.config.language)

        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(
                    self.WS_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                ) as ws:
                    # Send configuration
                    await ws.send_json({
                        "model": self.model,
                        "language_code": lang,
                        "sample_rate": self.config.sample_rate,
                        "encoding": "linear16",
                        "interim_results": self.config.interim_results,
                    })

                    # Create tasks for sending and receiving
                    async def send_audio():
                        async for chunk in audio_stream:
                            await ws.send_bytes(chunk)
                        # Signal end of audio
                        await ws.send_json({"type": "end"})

                    send_task = asyncio.create_task(send_audio())

                    # Receive results
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            data = json.loads(msg.data)

                            if data.get("type") == "transcript":
                                yield StreamingTranscriptionResult(
                                    text=data.get("text", ""),
                                    confidence=data.get("confidence", 0.9),
                                    is_final=data.get("is_final", False),
                                    speech_final=data.get("speech_final", False),
                                    language_detected=data.get("language_code"),
                                )

                            elif data.get("type") == "end":
                                break

                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            logger.error(f"Sarvam WebSocket error: {ws.exception()}")
                            break

                    await send_task

        except Exception as e:
            logger.error(f"Sarvam streaming error: {e}")

    async def start_stream(self, language: Optional[str] = None) -> str:
        """Start a streaming session"""
        session_id = str(uuid4())
        lang = self._map_language(language or self.config.language)

        # Create WebSocket connection
        session = aiohttp.ClientSession()
        ws = await session.ws_connect(
            self.WS_URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )

        # Send configuration
        await ws.send_json({
            "model": self.model,
            "language_code": lang,
            "sample_rate": self.config.sample_rate,
            "encoding": "linear16",
            "interim_results": self.config.interim_results,
        })

        result_queue: asyncio.Queue = asyncio.Queue()

        # Start receiver task
        async def receive_results():
            try:
                async for msg in ws:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        data = json.loads(msg.data)
                        if data.get("type") == "transcript":
                            await result_queue.put(StreamingTranscriptionResult(
                                text=data.get("text", ""),
                                confidence=data.get("confidence", 0.9),
                                is_final=data.get("is_final", False),
                                speech_final=data.get("speech_final", False),
                            ))
                        elif data.get("type") == "end":
                            break
            except Exception as e:
                logger.error(f"Sarvam receiver error: {e}")

        receiver_task = asyncio.create_task(receive_results())

        self._sessions[session_id] = {
            "session": session,
            "ws": ws,
            "queue": result_queue,
            "receiver": receiver_task,
        }

        logger.debug(f"Started Sarvam stream session: {session_id}")
        return session_id

    async def send_audio(self, session_id: str, audio_chunk: bytes) -> None:
        """Send audio chunk to stream"""
        sess = self._sessions.get(session_id)
        if sess and not sess["ws"].closed:
            await sess["ws"].send_bytes(audio_chunk)

    async def get_result(self, session_id: str) -> Optional[StreamingTranscriptionResult]:
        """Get next result from stream"""
        sess = self._sessions.get(session_id)
        if not sess:
            return None

        try:
            return sess["queue"].get_nowait()
        except asyncio.QueueEmpty:
            return None

    async def end_stream(self, session_id: str) -> Optional[TranscriptionResult]:
        """End stream and cleanup"""
        sess = self._sessions.pop(session_id, None)
        if not sess:
            return None

        try:
            # Signal end
            if not sess["ws"].closed:
                await sess["ws"].send_json({"type": "end"})
                await sess["ws"].close()

            # Cancel receiver
            sess["receiver"].cancel()

            # Close session
            await sess["session"].close()

            # Collect results
            full_text = ""
            while not sess["queue"].empty():
                result = await sess["queue"].get()
                if result.is_final:
                    full_text += result.text + " "

            logger.debug(f"Ended Sarvam stream session: {session_id}")

            return TranscriptionResult(
                text=full_text.strip(),
                confidence=0.9,
                is_final=True,
            ) if full_text else None

        except Exception as e:
            logger.error(f"Error ending Sarvam stream: {e}")
            return None

    def _map_language(self, language: str) -> str:
        """Map language code to Sarvam format"""
        return self.LANGUAGE_MAP.get(language, language)
