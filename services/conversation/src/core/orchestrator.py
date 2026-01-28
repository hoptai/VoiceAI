"""Call orchestrator - coordinates all conversation components"""
import asyncio
import base64
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator, Callable, Optional
from uuid import UUID

from shared.config import get_settings
from shared.models.enums import CallOutcome, CallStatus, TurnComplexity
from shared.utils.pii_sanitizer import sanitize_text

from .state_machine import StateMachine, ConversationContext, TransitionResult, create_state_machine
from .intent_classifier import classify_intent

logger = logging.getLogger(__name__)


@dataclass
class OrchestratorConfig:
    """Configuration for the call orchestrator"""
    max_latency_ms: int = 1500
    confidence_threshold: float = 0.6
    consecutive_low_confidence_limit: int = 3
    max_call_duration_seconds: int = 180
    silence_timeout_seconds: float = 8.0
    use_v2v_for_simple: bool = True


@dataclass
class ActiveCall:
    """Represents an active call being orchestrated"""
    call_id: str
    contact_id: str
    campaign_id: str
    context: ConversationContext
    state_machine: StateMachine
    start_time: datetime = field(default_factory=datetime.utcnow)
    confidence_history: list[float] = field(default_factory=list)
    is_active: bool = True
    current_audio_buffer: bytes = b""


@dataclass
class TurnResult:
    """Result of processing a conversation turn"""
    response_text: str
    response_audio: Optional[bytes] = None
    new_state: str = ""
    is_terminal: bool = False
    outcome: Optional[CallOutcome] = None
    should_escalate: bool = False
    escalation_reason: Optional[str] = None
    latency_ms: int = 0
    complexity: TurnComplexity = TurnComplexity.COMPLEX


class CallOrchestrator:
    """
    Main orchestrator for voice call lifecycle.

    Coordinates:
    - State machine transitions
    - Intent classification
    - Guardrail enforcement
    - Response generation
    - STT/TTS/V2V providers
    - Audit logging
    """

    def __init__(
        self,
        config: Optional[OrchestratorConfig] = None,
        stt_provider: Optional[Any] = None,
        tts_provider: Optional[Any] = None,
        v2v_provider: Optional[Any] = None,
        guardrail_engine: Optional[Any] = None,
        response_generator: Optional[Any] = None,
        event_logger: Optional[Any] = None,
    ):
        """
        Initialize the orchestrator.

        Args:
            config: Orchestrator configuration
            stt_provider: Speech-to-text provider
            tts_provider: Text-to-speech provider
            v2v_provider: Voice-to-voice provider (optional)
            guardrail_engine: Guardrail engine for validation
            response_generator: Response generator for approved templates
            event_logger: Event logger for audit trail
        """
        self.config = config or OrchestratorConfig()
        self.stt = stt_provider
        self.tts = tts_provider
        self.v2v = v2v_provider
        self.guardrails = guardrail_engine
        self.response_generator = response_generator
        self.event_logger = event_logger

        # Active calls registry
        self.active_calls: dict[str, ActiveCall] = {}

        # Load settings
        settings = get_settings()
        self.config.max_call_duration_seconds = settings.max_call_duration_seconds
        self.config.max_latency_ms = settings.max_response_latency_ms
        self.config.confidence_threshold = settings.confidence_threshold

    async def start_call(
        self,
        call_id: str,
        contact_id: str,
        campaign_id: str,
        flow_name: str = "motor_renewal",
        language: str = "en-IN",
        context_vars: Optional[dict] = None,
    ) -> TurnResult:
        """
        Start a new call and return the initial greeting.

        Args:
            call_id: Unique call identifier
            contact_id: Contact being called
            campaign_id: Campaign this call belongs to
            flow_name: Name of the flow configuration to use
            language: Initial language preference
            context_vars: Variables to inject (policy_expiry_date, etc.)

        Returns:
            TurnResult with initial greeting
        """
        start_time = datetime.utcnow()

        # Create state machine
        state_machine = create_state_machine(flow_name)

        # Create conversation context
        context = ConversationContext(
            call_id=call_id,
            contact_id=contact_id,
            campaign_id=campaign_id,
            language=language,
            context_vars=context_vars or {},
        )

        # Start state machine
        result = state_machine.start(context)

        # Create active call record
        active_call = ActiveCall(
            call_id=call_id,
            contact_id=contact_id,
            campaign_id=campaign_id,
            context=context,
            state_machine=state_machine,
        )
        self.active_calls[call_id] = active_call

        # Generate initial response
        response_text = await self._generate_response(
            result.response_keys,
            context.context_vars,
            language,
        )

        # Generate audio if TTS available
        response_audio = None
        if self.tts:
            response_audio = await self._synthesize_speech(response_text, language)

        # Log event
        await self._log_event(
            call_id=call_id,
            event_type="call_started",
            to_state=result.new_state,
            content=sanitize_text(response_text),
        )

        latency_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)

        logger.info(f"Call {call_id} started in state '{result.new_state}' ({latency_ms}ms)")

        return TurnResult(
            response_text=response_text,
            response_audio=response_audio,
            new_state=result.new_state,
            is_terminal=result.is_terminal,
            outcome=result.outcome,
            latency_ms=latency_ms,
            complexity=result.complexity,
        )

    async def process_audio(
        self,
        call_id: str,
        audio_data: bytes,
    ) -> Optional[TurnResult]:
        """
        Process incoming audio and return response if turn is complete.

        This method handles the audio buffer and VAD detection.
        It returns None while collecting audio, and a TurnResult
        when a complete utterance is detected.

        Args:
            call_id: Call identifier
            audio_data: Audio chunk (typically 20ms)

        Returns:
            TurnResult if turn complete, None otherwise
        """
        active_call = self.active_calls.get(call_id)
        if not active_call or not active_call.is_active:
            logger.warning(f"Audio received for unknown/inactive call: {call_id}")
            return None

        # Append to buffer
        active_call.current_audio_buffer += audio_data

        # TODO: Implement VAD (Voice Activity Detection) to detect end of speech
        # For now, this is a placeholder - in production use Silero VAD or similar

        return None

    async def process_utterance(
        self,
        call_id: str,
        transcribed_text: str,
        confidence: Optional[float] = None,
    ) -> TurnResult:
        """
        Process a complete user utterance.

        This is the main turn processing method, called after STT
        produces a final transcription.

        Args:
            call_id: Call identifier
            transcribed_text: Transcribed user speech
            confidence: STT confidence (optional)

        Returns:
            TurnResult with response
        """
        start_time = datetime.utcnow()

        active_call = self.active_calls.get(call_id)
        if not active_call:
            logger.error(f"Utterance received for unknown call: {call_id}")
            return TurnResult(
                response_text="I apologize, there was an error. Please call back.",
                is_terminal=True,
            )

        context = active_call.context
        state_machine = active_call.state_machine

        # Log STT event
        await self._log_event(
            call_id=call_id,
            event_type="stt_received",
            content=sanitize_text(transcribed_text),
        )

        # Check guardrails on input
        if self.guardrails:
            input_check = await self.guardrails.validate_input(transcribed_text)
            if not input_check.passed:
                if input_check.action == "escalate":
                    return await self._handle_escalation(
                        active_call,
                        input_check.violated_rule,
                    )
                elif input_check.redirect_response:
                    return TurnResult(
                        response_text=input_check.redirect_response,
                        new_state=context.current_state,
                        latency_ms=int((datetime.utcnow() - start_time).total_seconds() * 1000),
                    )

        # Classify intent
        previous_intents = [h.get("intent") for h in context.state_history[-3:] if h.get("intent")]
        intent, intent_confidence = await classify_intent(
            transcribed_text,
            context.current_state,
            context.language,
            previous_intents,
        )

        # Log intent
        await self._log_event(
            call_id=call_id,
            event_type="intent_detected",
            detected_intent=intent,
            intent_confidence=intent_confidence,
        )

        # Track confidence history
        active_call.confidence_history.append(intent_confidence)

        # Check for low confidence escalation
        if self._should_escalate_low_confidence(active_call):
            return await self._handle_escalation(
                active_call,
                "confidence_threshold",
            )

        # Process state transition
        transition_result = state_machine.process_intent(context, intent, intent_confidence)

        # Log state transition
        await self._log_event(
            call_id=call_id,
            event_type="state_transition",
            from_state=context.previous_state,
            to_state=transition_result.new_state,
            detected_intent=intent,
        )

        # Generate response
        response_text = await self._generate_response(
            transition_result.response_keys,
            context.context_vars,
            context.language,
        )

        # Validate response against guardrails
        if self.guardrails:
            output_check = await self.guardrails.validate_output(
                response_text,
                transition_result.new_state,
                transition_result.response_keys,
            )
            if not output_check.passed:
                response_text = await self._get_safe_fallback(context.language)

        # Synthesize speech
        response_audio = None
        if self.tts:
            # Use V2V for simple states if available and configured
            if (
                self.config.use_v2v_for_simple
                and self.v2v
                and transition_result.complexity == TurnComplexity.SIMPLE
            ):
                # V2V path - let V2V handle synthesis
                pass
            else:
                response_audio = await self._synthesize_speech(response_text, context.language)

        # Check for escalation from state machine
        should_escalate = transition_result.escalation_reason is not None

        # Calculate latency
        latency_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)

        # Log latency warning if needed
        if latency_ms > self.config.max_latency_ms:
            logger.warning(f"Call {call_id} turn latency {latency_ms}ms exceeds threshold")
            await self._log_event(
                call_id=call_id,
                event_type="latency_warning",
                latency_ms=latency_ms,
                metadata={"threshold": self.config.max_latency_ms},
            )

        # Handle terminal state
        if transition_result.is_terminal:
            await self._end_call(call_id, transition_result.outcome)

        logger.info(
            f"Call {call_id}: '{intent}' ({intent_confidence:.2f}) -> "
            f"'{transition_result.new_state}' ({latency_ms}ms)"
        )

        return TurnResult(
            response_text=response_text,
            response_audio=response_audio,
            new_state=transition_result.new_state,
            is_terminal=transition_result.is_terminal,
            outcome=transition_result.outcome,
            should_escalate=should_escalate,
            escalation_reason=transition_result.escalation_reason,
            latency_ms=latency_ms,
            complexity=transition_result.complexity,
        )

    async def handle_timeout(self, call_id: str) -> TurnResult:
        """Handle a silence timeout during the call"""
        active_call = self.active_calls.get(call_id)
        if not active_call:
            return TurnResult(
                response_text="",
                is_terminal=True,
            )

        # Process timeout through state machine
        result = active_call.state_machine.handle_timeout(active_call.context)

        response_text = await self._generate_response(
            result.response_keys,
            active_call.context.context_vars,
            active_call.context.language,
        )

        if result.is_terminal:
            await self._end_call(call_id, result.outcome)

        return TurnResult(
            response_text=response_text,
            new_state=result.new_state,
            is_terminal=result.is_terminal,
            outcome=result.outcome,
        )

    async def handle_transfer_result(
        self,
        call_id: str,
        success: bool,
    ) -> TurnResult:
        """Handle the result of a call transfer attempt"""
        active_call = self.active_calls.get(call_id)
        if not active_call:
            return TurnResult(
                response_text="",
                is_terminal=True,
            )

        result = active_call.state_machine.handle_transfer_result(
            active_call.context,
            success,
        )

        response_text = await self._generate_response(
            result.response_keys,
            active_call.context.context_vars,
            active_call.context.language,
        )

        if result.is_terminal:
            await self._end_call(call_id, result.outcome)

        return TurnResult(
            response_text=response_text,
            new_state=result.new_state,
            is_terminal=result.is_terminal,
            outcome=result.outcome,
        )

    async def end_call(
        self,
        call_id: str,
        reason: str = "external",
        outcome: Optional[CallOutcome] = None,
    ) -> None:
        """End a call externally (e.g., customer hung up)"""
        await self._end_call(call_id, outcome)

    def get_active_call(self, call_id: str) -> Optional[ActiveCall]:
        """Get active call context"""
        return self.active_calls.get(call_id)

    def _should_escalate_low_confidence(self, active_call: ActiveCall) -> bool:
        """Check if we should escalate due to low confidence"""
        if len(active_call.confidence_history) < self.config.consecutive_low_confidence_limit:
            return False

        recent = active_call.confidence_history[-self.config.consecutive_low_confidence_limit:]
        return all(c < self.config.confidence_threshold for c in recent)

    async def _handle_escalation(
        self,
        active_call: ActiveCall,
        reason: str,
    ) -> TurnResult:
        """Handle escalation to human agent"""
        active_call.context.escalation_reason = reason

        # Transition to escalation state
        active_call.context.current_state = "human_escalation"

        # Log escalation
        await self._log_event(
            call_id=active_call.call_id,
            event_type="escalation_triggered",
            metadata={"reason": reason},
        )

        # Get escalation response
        response_text = await self._generate_response(
            ["escalation_message"],
            active_call.context.context_vars,
            active_call.context.language,
        )

        return TurnResult(
            response_text=response_text,
            new_state="human_escalation",
            should_escalate=True,
            escalation_reason=reason,
        )

    async def _generate_response(
        self,
        response_keys: list[str],
        context_vars: dict,
        language: str,
    ) -> str:
        """Generate response from approved templates"""
        if self.response_generator:
            return await self.response_generator.generate(
                response_keys,
                context_vars,
                language,
            )

        # Fallback to simple key lookup
        # In production, this would use the response generator
        return f"[Response: {response_keys[0] if response_keys else 'default'}]"

    async def _synthesize_speech(
        self,
        text: str,
        language: str,
    ) -> Optional[bytes]:
        """Synthesize text to speech"""
        if not self.tts:
            return None

        try:
            result = await self.tts.synthesize(text, language=language)
            return result.audio_data
        except Exception as e:
            logger.error(f"TTS synthesis failed: {e}")
            return None

    async def _get_safe_fallback(self, language: str) -> str:
        """Get safe fallback response"""
        fallbacks = {
            "en-IN": "I apologize, I didn't quite understand. Could you please repeat that?",
            "hi-IN": "Maaf kijiye, mujhe samajh nahi aaya. Kya aap dobara bol sakte hain?",
            "hinglish": "Sorry, mujhe samajh nahi aaya. Please repeat kar sakte hain?",
        }
        return fallbacks.get(language, fallbacks["en-IN"])

    async def _end_call(
        self,
        call_id: str,
        outcome: Optional[CallOutcome],
    ) -> None:
        """Clean up call resources"""
        active_call = self.active_calls.get(call_id)
        if active_call:
            active_call.is_active = False

            # Log call ended
            await self._log_event(
                call_id=call_id,
                event_type="call_ended",
                metadata={
                    "outcome": outcome.value if outcome else None,
                    "duration_seconds": int((datetime.utcnow() - active_call.start_time).total_seconds()),
                    "total_turns": active_call.context.total_turns,
                },
            )

            # Remove from active calls
            del self.active_calls[call_id]

            logger.info(f"Call {call_id} ended with outcome: {outcome}")

    async def _log_event(
        self,
        call_id: str,
        event_type: str,
        from_state: Optional[str] = None,
        to_state: Optional[str] = None,
        detected_intent: Optional[str] = None,
        intent_confidence: Optional[float] = None,
        content: Optional[str] = None,
        latency_ms: Optional[int] = None,
        metadata: Optional[dict] = None,
    ) -> None:
        """Log a call event"""
        if self.event_logger:
            await self.event_logger.log_event(
                call_id=call_id,
                event_type=event_type,
                from_state=from_state,
                to_state=to_state,
                detected_intent=detected_intent,
                intent_confidence=intent_confidence,
                content_sanitized=content,
                latency_ms=latency_ms,
                metadata=metadata,
            )
        else:
            # Simple logging fallback
            logger.debug(
                f"Event [{event_type}] call={call_id} "
                f"state={from_state}->{to_state} intent={detected_intent}"
            )


# Singleton orchestrator instance
_orchestrator: Optional[CallOrchestrator] = None


def get_orchestrator() -> CallOrchestrator:
    """Get the singleton orchestrator instance"""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = CallOrchestrator()
    return _orchestrator


def set_orchestrator(orchestrator: CallOrchestrator) -> None:
    """Set the singleton orchestrator instance (for testing)"""
    global _orchestrator
    _orchestrator = orchestrator
