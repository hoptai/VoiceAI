"""Enumerations for VoiceAI Platform"""
from enum import Enum


class CallStatus(str, Enum):
    """Status of a call"""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    VOICEMAIL = "voicemail"
    INVALID_NUMBER = "invalid_number"


class CallOutcome(str, Enum):
    """Outcome/disposition of a completed call"""

    INTERESTED = "interested"
    CALLBACK_REQUESTED = "callback_requested"
    NOT_INTERESTED = "not_interested"
    ALREADY_RENEWED = "already_renewed"
    WRONG_NUMBER = "wrong_number"
    HUMAN_ESCALATION = "human_escalation"
    LANGUAGE_ISSUE = "language_issue"
    AUTO_ABORTED = "auto_aborted"
    SYSTEM_ERROR = "system_error"


class CampaignStatus(str, Enum):
    """Status of a campaign"""

    DRAFT = "draft"
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class EscalationReason(str, Enum):
    """Reason for escalating to human agent"""

    PRICING_QUESTION = "pricing_question"
    COMPARISON_REQUEST = "comparison_request"
    CUSTOMER_CONFUSION = "customer_confusion"
    CUSTOMER_ANGER = "customer_anger"
    CONFIDENCE_THRESHOLD = "confidence_threshold"
    EXPLICIT_REQUEST = "explicit_request"
    BLOCKED_TOPIC_ATTEMPTED = "blocked_topic_attempted"
    LANGUAGE_ISSUE = "language_issue"


class ServiceType(str, Enum):
    """Type of service for cost tracking"""

    TELEPHONY = "telephony"
    STT = "stt"
    TTS = "tts"
    LLM = "llm"
    V2V = "v2v"
    INFRA = "infra"
    STORAGE = "storage"
    BANDWIDTH = "bandwidth"


class TurnComplexity(str, Enum):
    """Complexity classification for hybrid V2V routing"""

    SIMPLE = "simple"
    COMPLEX = "complex"


class Intent(str, Enum):
    """Supported intents for motor insurance renewal"""

    CONSENT_GIVEN = "consent_given"
    CONSENT_DENIED = "consent_denied"
    INTERESTED = "interested"
    NOT_INTERESTED = "not_interested"
    CALL_LATER = "call_later"
    ALREADY_RENEWED = "already_renewed"
    WRONG_NUMBER = "wrong_number"
    WANTS_HUMAN = "wants_human"
    LANGUAGE_ISSUE = "language_issue"
    PRICING_QUESTION = "pricing_question"
    COMPARISON_REQUEST = "comparison_request"
    CALLBACK_TIME_PROVIDED = "callback_time_provided"
    CONFIRMED = "confirmed"
    UNCLEAR = "unclear"


class Language(str, Enum):
    """Supported languages"""

    ENGLISH_IN = "en-IN"
    HINDI = "hi-IN"
    HINGLISH = "hinglish"


class TelephonyProvider(str, Enum):
    """Telephony providers"""

    TWILIO = "twilio"
    EXOTEL = "exotel"
    PLIVO = "plivo"


class STTProvider(str, Enum):
    """Speech-to-Text providers"""

    DEEPGRAM = "deepgram"
    SARVAM = "sarvam"
    WHISPER = "whisper"


class TTSProvider(str, Enum):
    """Text-to-Speech providers"""

    ELEVENLABS = "elevenlabs"
    SARVAM = "sarvam"
    COQUI = "coqui"


class V2VProvider(str, Enum):
    """Voice-to-Voice providers"""

    ULTRAVOX = "ultravox"
    OPENAI_REALTIME = "openai_realtime"
