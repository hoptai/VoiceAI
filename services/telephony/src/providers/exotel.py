"""Exotel telephony provider implementation for India"""
import logging
from typing import Optional
from urllib.parse import urljoin

import aiohttp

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


class ExotelProvider(TelephonyProvider):
    """Exotel telephony provider for Indian market"""

    provider_name = "exotel"

    # Exotel API endpoints
    API_VERSION = "v1"

    def __init__(self, config: ProviderConfig):
        super().__init__(config)

        self.api_key = config.api_key
        self.api_token = config.api_secret or config.extra_config.get("api_token")
        self.account_sid = config.account_sid or config.extra_config.get("account_sid")
        self.subdomain = config.extra_config.get("subdomain", "api")
        self.caller_id = config.from_number or config.extra_config.get("caller_id")

        # Build base URL
        self.base_url = f"https://{self.subdomain}.exotel.com/{self.API_VERSION}/Accounts/{self.account_sid}"

    def _get_auth(self) -> aiohttp.BasicAuth:
        """Get basic auth for Exotel API"""
        return aiohttp.BasicAuth(self.api_key, self.api_token)

    async def initiate_call(
        self,
        to_number: str,
        from_number: Optional[str] = None,
        webhook_url: Optional[str] = None,
        status_callback_url: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> CallInitiationResult:
        """Initiate an outbound call via Exotel"""
        try:
            call_id = metadata.get("call_id", "") if metadata else ""

            # Build webhook URLs if not provided
            if webhook_url is None:
                webhook_url = self.get_webhook_url(f"voice?call_id={call_id}")

            if status_callback_url is None:
                status_callback_url = self.get_webhook_url("status")

            # Exotel call API
            url = f"{self.base_url}/Calls/connect.json"

            payload = {
                "From": self.caller_id,
                "To": to_number,
                "CallerId": from_number or self.caller_id,
                "Url": webhook_url,
                "StatusCallback": status_callback_url,
                "StatusCallbackEvents[0]": "terminal",
                "StatusCallbackEvents[1]": "answered",
                "CustomField": call_id,
                "TimeLimit": 180,  # 3 minutes max
                "TimeOut": 30,  # Ring timeout
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    auth=self._get_auth(),
                    data=payload,
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        call_data = data.get("Call", {})

                        logger.info(f"Exotel call initiated: {call_data.get('Sid')} to {to_number}")

                        return CallInitiationResult(
                            success=True,
                            call_sid=call_data.get("Sid", ""),
                            provider=self.provider_name,
                            metadata={
                                "to": to_number,
                                "from": from_number or self.caller_id,
                                "exotel_status": call_data.get("Status"),
                            },
                        )
                    else:
                        error_text = await response.text()
                        logger.error(f"Exotel call initiation failed: {error_text}")

                        return CallInitiationResult(
                            success=False,
                            call_sid="",
                            provider=self.provider_name,
                            error_message=error_text,
                            error_code=str(response.status),
                        )

        except Exception as e:
            logger.error(f"Failed to initiate Exotel call to {to_number}: {e}")
            return CallInitiationResult(
                success=False,
                call_sid="",
                provider=self.provider_name,
                error_message=str(e),
            )

    async def get_call_status(self, call_sid: str) -> CallStatus:
        """Get current call status from Exotel"""
        try:
            url = f"{self.base_url}/Calls/{call_sid}.json"

            async with aiohttp.ClientSession() as session:
                async with session.get(url, auth=self._get_auth()) as response:
                    if response.status == 200:
                        data = await response.json()
                        call_data = data.get("Call", {})

                        # Map Exotel status to our enum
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

                        exotel_status = call_data.get("Status", "").lower()

                        return CallStatus(
                            call_sid=call_sid,
                            status=status_map.get(exotel_status, TelephonyCallStatus.FAILED),
                            direction=CallDirection.OUTBOUND,
                            duration_seconds=int(call_data.get("Duration", 0)) if call_data.get("Duration") else None,
                            from_number=call_data.get("From"),
                            to_number=call_data.get("To"),
                        )

                    else:
                        return CallStatus(
                            call_sid=call_sid,
                            status=TelephonyCallStatus.FAILED,
                            direction=CallDirection.OUTBOUND,
                            error_message=f"API returned {response.status}",
                        )

        except Exception as e:
            logger.error(f"Failed to get Exotel call status for {call_sid}: {e}")
            return CallStatus(
                call_sid=call_sid,
                status=TelephonyCallStatus.FAILED,
                direction=CallDirection.OUTBOUND,
                error_message=str(e),
            )

    async def end_call(self, call_sid: str) -> bool:
        """End an active Exotel call"""
        try:
            url = f"{self.base_url}/Calls/{call_sid}.json"

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    auth=self._get_auth(),
                    data={"Status": "completed"},
                ) as response:
                    if response.status == 200:
                        logger.info(f"Exotel call ended: {call_sid}")
                        return True
                    else:
                        logger.error(f"Failed to end Exotel call {call_sid}: {response.status}")
                        return False

        except Exception as e:
            logger.error(f"Failed to end Exotel call {call_sid}: {e}")
            return False

    async def transfer_call(
        self,
        call_sid: str,
        to_number: str,
        announce_message: Optional[str] = None,
    ) -> bool:
        """Transfer call to another number via Exotel"""
        try:
            # Exotel uses a different approach - we need to update the call with new TwiML
            url = f"{self.base_url}/Calls/{call_sid}.json"

            # Generate ExoML for transfer
            exoml = self._generate_transfer_exoml(to_number, announce_message)

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    auth=self._get_auth(),
                    data={"Url": exoml},  # Exotel fetches ExoML from URL
                ) as response:
                    if response.status == 200:
                        logger.info(f"Exotel call {call_sid} transferred to {to_number}")
                        return True
                    else:
                        logger.error(f"Failed to transfer Exotel call {call_sid}: {response.status}")
                        return False

        except Exception as e:
            logger.error(f"Failed to transfer Exotel call {call_sid}: {e}")
            return False

    def _generate_transfer_exoml(self, to_number: str, announce_message: Optional[str] = None) -> str:
        """Generate ExoML for call transfer"""
        exoml = '<?xml version="1.0" encoding="UTF-8"?><Response>'

        if announce_message:
            exoml += f'<Say voice="female">{announce_message}</Say>'

        exoml += f'<Dial timeout="30"><Number>{to_number}</Number></Dial>'
        exoml += '</Response>'

        return exoml

    def generate_stream_response(self, call_id: str) -> str:
        """Generate ExoML for WebSocket media streaming"""
        # Exotel WebSocket streaming format
        ws_url = f"{self.config.webhook_base_url.replace('http', 'ws')}/media-stream/{call_id}"

        exoml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{ws_url}" track="both_tracks" />
    </Connect>
</Response>'''

        return exoml

    def generate_say_response(self, message: str, language: str = "en-IN") -> str:
        """Generate ExoML for text-to-speech"""
        # Exotel voice options
        voice = "female"  # Exotel supports 'male' and 'female'

        exoml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say voice="{voice}">{message}</Say>
</Response>'''

        return exoml

    async def get_call_cost(self, call_sid: str) -> Optional[CallCostEstimate]:
        """Get call cost from Exotel"""
        try:
            url = f"{self.base_url}/Calls/{call_sid}.json"

            async with aiohttp.ClientSession() as session:
                async with session.get(url, auth=self._get_auth()) as response:
                    if response.status == 200:
                        data = await response.json()
                        call_data = data.get("Call", {})

                        duration = int(call_data.get("Duration", 0))
                        price = float(call_data.get("Price", 0))

                        if duration and price:
                            return CallCostEstimate(
                                call_sid=call_sid,
                                duration_seconds=duration,
                                cost_per_minute=price / (duration / 60) if duration > 0 else 0,
                                total_cost=price,
                                currency="INR",
                            )
                        return None

        except Exception as e:
            logger.error(f"Failed to get Exotel call cost for {call_sid}: {e}")
            return None

    @staticmethod
    def parse_webhook_data(json_data: dict) -> dict:
        """Parse Exotel webhook JSON data into standardized format"""
        call_data = json_data.get("Call", json_data)

        return {
            "call_sid": call_data.get("Sid"),
            "status": call_data.get("Status"),
            "from_number": call_data.get("From"),
            "to_number": call_data.get("To"),
            "direction": call_data.get("Direction", "outbound"),
            "duration": call_data.get("Duration"),
            "custom_field": call_data.get("CustomField"),
            "digits": call_data.get("Digits"),
            "recording_url": call_data.get("RecordingUrl"),
        }
