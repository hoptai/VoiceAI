"""Deepgram Speech-to-Text provider"""
import asyncio
import logging
from typing import AsyncIterator, Optional
from uuid import uuid4

from deepgram import DeepgramClient, LiveTranscriptionEvents, PrerecordedOptions, LiveOptions

from .base import (
    STTProvider,
    STTConfig,
    TranscriptionResult,
    StreamingTranscriptionResult,
)

logger = logging.getLogger(__name__)


class DeepgramSTTProvider(STTProvider):
    """Deepgram STT provider - excellent for English and Indian English"""

    provider_name = "deepgram"

    # Language mapping
    LANGUAGE_MAP = {
        "en-IN": "en-IN",
        "en-US": "en-US",
        "hi-IN": "hi",
        "hinglish": "hi",  # Deepgram handles code-switching
    }

    def __init__(self, config: STTConfig):
        super().__init__(config)
        self.client = DeepgramClient(config.api_key)
        self.model = config.model if config.model != "default" else "nova-2"

        # Active streaming sessions
        self._sessions: dict[str, dict] = {}

    async def transcribe(
        self,
        audio_data: bytes,
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        """Transcribe complete audio"""
        try:
            lang = self._map_language(language or self.config.language)

            options = PrerecordedOptions(
                model=self.model,
                language=lang,
                punctuate=self.config.enable_punctuation,
                utterances=True,
                smart_format=True,
            )

            # Create audio source
            source = {"buffer": audio_data, "mimetype": "audio/wav"}

            response = await asyncio.to_thread(
                self.client.listen.prerecorded.v("1").transcribe_file,
                source,
                options,
            )

            # Extract result
            result = response.results
            if result and result.channels and result.channels[0].alternatives:
                alt = result.channels[0].alternatives[0]

                words = []
                if self.config.enable_word_timestamps and alt.words:
                    words = [
                        {
                            "word": w.word,
                            "start": w.start,
                            "end": w.end,
                            "confidence": w.confidence,
                        }
                        for w in alt.words
                    ]

                return TranscriptionResult(
                    text=alt.transcript,
                    confidence=alt.confidence,
                    language_detected=result.channels[0].detected_language,
                    is_final=True,
                    words=words,
                )

            return TranscriptionResult(
                text="",
                confidence=0.0,
                is_final=True,
            )

        except Exception as e:
            logger.error(f"Deepgram transcription failed: {e}")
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
        result_queue: asyncio.Queue[StreamingTranscriptionResult] = asyncio.Queue()

        options = LiveOptions(
            model=self.model,
            language=lang,
            punctuate=self.config.enable_punctuation,
            interim_results=self.config.interim_results,
            endpointing=self.config.endpointing_ms,
            vad_events=True,
            encoding=self.config.encoding,
            sample_rate=self.config.sample_rate,
        )

        connection = self.client.listen.live.v("1").options(options)

        async def on_transcript(_, result, **kwargs):
            if result.channel and result.channel.alternatives:
                alt = result.channel.alternatives[0]
                await result_queue.put(StreamingTranscriptionResult(
                    text=alt.transcript,
                    confidence=alt.confidence,
                    is_final=result.is_final,
                    is_endpoint=result.speech_final,
                    speech_final=result.speech_final,
                    language_detected=result.channel.detected_language,
                ))

        connection.on(LiveTranscriptionEvents.Transcript, on_transcript)

        try:
            await connection.start()

            # Start feeding audio
            async def feed_audio():
                async for chunk in audio_stream:
                    connection.send(chunk)
                await connection.finish()

            feed_task = asyncio.create_task(feed_audio())

            # Yield results
            while not feed_task.done() or not result_queue.empty():
                try:
                    result = await asyncio.wait_for(result_queue.get(), timeout=0.1)
                    yield result
                except asyncio.TimeoutError:
                    continue

            await feed_task

        except Exception as e:
            logger.error(f"Deepgram streaming failed: {e}")
        finally:
            await connection.finish()

    async def start_stream(self, language: Optional[str] = None) -> str:
        """Start a streaming session"""
        session_id = str(uuid4())
        lang = self._map_language(language or self.config.language)

        options = LiveOptions(
            model=self.model,
            language=lang,
            punctuate=self.config.enable_punctuation,
            interim_results=self.config.interim_results,
            endpointing=self.config.endpointing_ms,
            encoding=self.config.encoding,
            sample_rate=self.config.sample_rate,
        )

        connection = self.client.listen.live.v("1").options(options)
        result_queue: asyncio.Queue = asyncio.Queue()

        async def on_transcript(_, result, **kwargs):
            if result.channel and result.channel.alternatives:
                alt = result.channel.alternatives[0]
                await result_queue.put(StreamingTranscriptionResult(
                    text=alt.transcript,
                    confidence=alt.confidence,
                    is_final=result.is_final,
                    speech_final=result.speech_final,
                ))

        connection.on(LiveTranscriptionEvents.Transcript, on_transcript)
        await connection.start()

        self._sessions[session_id] = {
            "connection": connection,
            "queue": result_queue,
        }

        logger.debug(f"Started Deepgram stream session: {session_id}")
        return session_id

    async def send_audio(self, session_id: str, audio_chunk: bytes) -> None:
        """Send audio chunk to stream"""
        session = self._sessions.get(session_id)
        if session:
            session["connection"].send(audio_chunk)

    async def get_result(self, session_id: str) -> Optional[StreamingTranscriptionResult]:
        """Get next result from stream"""
        session = self._sessions.get(session_id)
        if not session:
            return None

        try:
            return session["queue"].get_nowait()
        except asyncio.QueueEmpty:
            return None

    async def end_stream(self, session_id: str) -> Optional[TranscriptionResult]:
        """End stream and cleanup"""
        session = self._sessions.pop(session_id, None)
        if not session:
            return None

        await session["connection"].finish()

        # Collect any remaining results
        full_text = ""
        while not session["queue"].empty():
            result = await session["queue"].get()
            if result.is_final:
                full_text += result.text + " "

        logger.debug(f"Ended Deepgram stream session: {session_id}")

        return TranscriptionResult(
            text=full_text.strip(),
            confidence=0.9,
            is_final=True,
        ) if full_text else None

    def _map_language(self, language: str) -> str:
        """Map language code to Deepgram format"""
        return self.LANGUAGE_MAP.get(language, language)
