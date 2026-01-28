"""Base classes for telephony providers"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional, Protocol

from pydantic import BaseModel


class CallDirection(str, Enum):
    """Direction of the call"""
    OUTBOUND = "outbound"
    INBOUND = "inbound"


class TelephonyCallStatus(str, Enum):
    """Status of a telephony call"""
    QUEUED = "queued"
    RINGING = "ringing"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    BUSY = "busy"
    FAILED = "failed"
    NO_ANSWER = "no-answer"
    CANCELED = "canceled"


@dataclass
class CallInitiationResult:
    """Result of initiating a call"""
    success: bool
    call_sid: str
    provider: str
    error_message: Optional[str] = None
    error_code: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass
class CallStatus:
    """Current status of a call"""
    call_sid: str
    status: TelephonyCallStatus
    direction: CallDirection
    duration_seconds: Optional[int] = None
    from_number: Optional[str] = None
    to_number: Optional[str] = None
    answered_by: Optional[str] = None  # 'human', 'machine', 'unknown'
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class CallCostEstimate:
    """Estimated cost for a call"""
    call_sid: str
    duration_seconds: int
    cost_per_minute: float
    total_cost: float
    currency: str = "USD"


class ProviderConfig(BaseModel):
    """Configuration for a telephony provider"""
    provider_name: str
    api_key: str
    api_secret: Optional[str] = None
    account_sid: Optional[str] = None
    from_number: Optional[str] = None
    webhook_base_url: str
    extra_config: dict = {}


class WebSocketHandler(Protocol):
    """Protocol for WebSocket handlers"""

    async def on_connect(self, call_sid: str) -> None:
        """Called when WebSocket connects"""
        ...

    async def on_audio_received(self, call_sid: str, audio_data: bytes) -> None:
        """Called when audio is received from the call"""
        ...

    async def send_audio(self, call_sid: str, audio_data: bytes) -> None:
        """Send audio to the call"""
        ...

    async def on_disconnect(self, call_sid: str) -> None:
        """Called when WebSocket disconnects"""
        ...


class TelephonyProvider(ABC):
    """Abstract base class for telephony providers"""

    provider_name: str

    def __init__(self, config: ProviderConfig):
        self.config = config
        self.provider_name = config.provider_name

    @abstractmethod
    async def initiate_call(
        self,
        to_number: str,
        from_number: Optional[str] = None,
        webhook_url: Optional[str] = None,
        status_callback_url: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> CallInitiationResult:
        """
        Initiate an outbound call.

        Args:
            to_number: Destination phone number (E.164 format)
            from_number: Caller ID (defaults to config)
            webhook_url: URL for call control webhooks
            status_callback_url: URL for status updates
            metadata: Additional metadata to attach

        Returns:
            CallInitiationResult with call_sid and status
        """
        pass

    @abstractmethod
    async def get_call_status(self, call_sid: str) -> CallStatus:
        """
        Get the current status of a call.

        Args:
            call_sid: The call identifier

        Returns:
            CallStatus with current state
        """
        pass

    @abstractmethod
    async def end_call(self, call_sid: str) -> bool:
        """
        Terminate an active call.

        Args:
            call_sid: The call identifier

        Returns:
            True if successfully ended
        """
        pass

    @abstractmethod
    async def transfer_call(
        self,
        call_sid: str,
        to_number: str,
        announce_message: Optional[str] = None,
    ) -> bool:
        """
        Transfer a call to another number.

        Args:
            call_sid: The call identifier
            to_number: Destination for transfer
            announce_message: Optional message to play before transfer

        Returns:
            True if transfer initiated successfully
        """
        pass

    @abstractmethod
    def generate_stream_response(self, call_id: str) -> str:
        """
        Generate the response (TwiML/ExoML) for WebSocket streaming.

        Args:
            call_id: Internal call ID for WebSocket routing

        Returns:
            XML response string
        """
        pass

    @abstractmethod
    async def get_call_cost(self, call_sid: str) -> Optional[CallCostEstimate]:
        """
        Get the cost estimate for a call.

        Args:
            call_sid: The call identifier

        Returns:
            CallCostEstimate or None if not available
        """
        pass

    def get_webhook_url(self, endpoint: str) -> str:
        """Build full webhook URL"""
        base = self.config.webhook_base_url.rstrip("/")
        return f"{base}/webhooks/{self.provider_name}/{endpoint}"
