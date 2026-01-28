"""Twilio telephony provider implementation"""
import logging
from typing import Optional

from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse, Connect, Stream

from .base import (
    TelephonyProvider,
    ProviderConfig,
    CallInitiationResult,
    CallStatus,
    CallCostEstimate,
    TelephonyCallStatus,
    CallDirection,
)

logger = logging.getLogger(__name__)


class TwilioProvider(TelephonyProvider):
    """Twilio telephony provider"""

    provider_name = "twilio"

    def __init__(self, config: ProviderConfig):
        super().__init__(config)
        self.client = Client(
            config.account_sid or config.extra_config.get("account_sid"),
            config.api_key,
        )
        self.from_number = config.from_number or config.extra_config.get("from_number")

    async def initiate_call(
        self,
        to_number: str,
        from_number: Optional[str] = None,
        webhook_url: Optional[str] = None,
        status_callback_url: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> CallInitiationResult:
        """Initiate an outbound call via Twilio"""
        try:
            # Build webhook URL if not provided
            if webhook_url is None:
                call_id = metadata.get("call_id", "") if metadata else ""
                webhook_url = self.get_webhook_url(f"voice?call_id={call_id}")

            if status_callback_url is None:
                status_callback_url = self.get_webhook_url("status")

            # Initiate the call
            call = self.client.calls.create(
                to=to_number,
                from_=from_number or self.from_number,
                url=webhook_url,
                status_callback=status_callback_url,
                status_callback_event=["initiated", "ringing", "answered", "completed"],
                status_callback_method="POST",
                # Answering Machine Detection
                machine_detection="Enable",
                machine_detection_timeout=5,
                async_amd=True,
                async_amd_status_callback=f"{status_callback_url}/amd",
                # Timeout settings
                timeout=30,  # Ring for 30 seconds
            )

            logger.info(f"Twilio call initiated: {call.sid} to {to_number}")

            return CallInitiationResult(
                success=True,
                call_sid=call.sid,
                provider=self.provider_name,
                metadata={"to": to_number, "from": from_number or self.from_number},
            )

        except Exception as e:
            logger.error(f"Failed to initiate Twilio call to {to_number}: {e}")
            return CallInitiationResult(
                success=False,
                call_sid="",
                provider=self.provider_name,
                error_message=str(e),
                error_code=getattr(e, "code", None),
            )

    async def get_call_status(self, call_sid: str) -> CallStatus:
        """Get current call status from Twilio"""
        try:
            call = self.client.calls(call_sid).fetch()

            # Map Twilio status to our enum
            status_map = {
                "queued": TelephonyCallStatus.QUEUED,
                "ringing": TelephonyCallStatus.RINGING,
                "in-progress": TelephonyCallStatus.IN_PROGRESS,
                "completed": TelephonyCallStatus.COMPLETED,
                "busy": TelephonyCallStatus.BUSY,
                "failed": TelephonyCallStatus.FAILED,
                "no-answer": TelephonyCallStatus.NO_ANSWER,
                "canceled": TelephonyCallStatus.CANCELED,
            }

            return CallStatus(
                call_sid=call_sid,
                status=status_map.get(call.status, TelephonyCallStatus.FAILED),
                direction=CallDirection.OUTBOUND if call.direction == "outbound-api" else CallDirection.INBOUND,
                duration_seconds=int(call.duration) if call.duration else None,
                from_number=call.from_,
                to_number=call.to,
                answered_by=call.answered_by,
            )

        except Exception as e:
            logger.error(f"Failed to get Twilio call status for {call_sid}: {e}")
            return CallStatus(
                call_sid=call_sid,
                status=TelephonyCallStatus.FAILED,
                direction=CallDirection.OUTBOUND,
                error_message=str(e),
            )

    async def end_call(self, call_sid: str) -> bool:
        """End an active Twilio call"""
        try:
            self.client.calls(call_sid).update(status="completed")
            logger.info(f"Twilio call ended: {call_sid}")
            return True
        except Exception as e:
            logger.error(f"Failed to end Twilio call {call_sid}: {e}")
            return False

    async def transfer_call(
        self,
        call_sid: str,
        to_number: str,
        announce_message: Optional[str] = None,
    ) -> bool:
        """Transfer call to another number"""
        try:
            response = VoiceResponse()

            if announce_message:
                response.say(
                    announce_message,
                    voice="Polly.Aditi",  # Indian English voice
                    language="en-IN",
                )

            response.dial(to_number, timeout=30)

            self.client.calls(call_sid).update(twiml=str(response))
            logger.info(f"Twilio call {call_sid} transferred to {to_number}")
            return True

        except Exception as e:
            logger.error(f"Failed to transfer Twilio call {call_sid}: {e}")
            return False

    def generate_stream_response(self, call_id: str) -> str:
        """Generate TwiML for WebSocket media streaming"""
        response = VoiceResponse()

        # Connect to WebSocket for bidirectional audio
        connect = Connect()
        stream = Stream(
            url=f"{self.config.webhook_base_url.replace('http', 'ws')}/media-stream/{call_id}",
            track="both_tracks",
        )
        connect.append(stream)
        response.append(connect)

        return str(response)

    def generate_say_response(self, message: str, language: str = "en-IN") -> str:
        """Generate TwiML for text-to-speech"""
        response = VoiceResponse()

        # Select voice based on language
        voice_map = {
            "en-IN": "Polly.Aditi",
            "hi-IN": "Polly.Aditi",  # Aditi supports Hindi
            "hinglish": "Polly.Aditi",
        }

        response.say(
            message,
            voice=voice_map.get(language, "Polly.Aditi"),
            language=language if language != "hinglish" else "en-IN",
        )

        return str(response)

    async def get_call_cost(self, call_sid: str) -> Optional[CallCostEstimate]:
        """Get call cost from Twilio"""
        try:
            call = self.client.calls(call_sid).fetch()

            if call.price and call.duration:
                return CallCostEstimate(
                    call_sid=call_sid,
                    duration_seconds=int(call.duration),
                    cost_per_minute=abs(float(call.price)) / (int(call.duration) / 60) if int(call.duration) > 0 else 0,
                    total_cost=abs(float(call.price)),
                    currency=call.price_unit or "USD",
                )
            return None

        except Exception as e:
            logger.error(f"Failed to get Twilio call cost for {call_sid}: {e}")
            return None

    @staticmethod
    def parse_webhook_data(form_data: dict) -> dict:
        """Parse Twilio webhook form data into standardized format"""
        return {
            "call_sid": form_data.get("CallSid"),
            "status": form_data.get("CallStatus"),
            "from_number": form_data.get("From"),
            "to_number": form_data.get("To"),
            "direction": form_data.get("Direction"),
            "duration": form_data.get("CallDuration"),
            "answered_by": form_data.get("AnsweredBy"),
            "digits": form_data.get("Digits"),
            "speech_result": form_data.get("SpeechResult"),
            "confidence": form_data.get("Confidence"),
        }
