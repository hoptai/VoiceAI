"""Intent classification using LLM as executor"""
import json
import logging
from typing import Optional

from openai import AsyncOpenAI

from shared.config import get_settings
from shared.models.enums import Intent

logger = logging.getLogger(__name__)


# State-specific intent mappings
STATE_INTENTS: dict[str, list[str]] = {
    "greeting": [
        Intent.CONSENT_GIVEN.value,
        Intent.CONSENT_DENIED.value,
        Intent.UNCLEAR.value,
        Intent.WANTS_HUMAN.value,
        Intent.LANGUAGE_ISSUE.value,
    ],
    "greeting_retry": [
        Intent.CONSENT_GIVEN.value,
        Intent.CONSENT_DENIED.value,
        Intent.UNCLEAR.value,
    ],
    "policy_reminder": [
        Intent.INTERESTED.value,
        Intent.NOT_INTERESTED.value,
        Intent.ALREADY_RENEWED.value,
        Intent.CALL_LATER.value,
        Intent.WANTS_HUMAN.value,
        Intent.PRICING_QUESTION.value,
        Intent.COMPARISON_REQUEST.value,
        Intent.LANGUAGE_ISSUE.value,
        Intent.WRONG_NUMBER.value,
    ],
    "collect_callback_preference": [
        Intent.CALLBACK_TIME_PROVIDED.value,
        "wants_immediate",
        Intent.UNCLEAR.value,
    ],
    "confirm_callback": [
        Intent.CONFIRMED.value,
        "change_time",
        "cancel",
    ],
    "objection_handling": [
        Intent.INTERESTED.value,
        Intent.NOT_INTERESTED.value,
        Intent.WANTS_HUMAN.value,
        Intent.PRICING_QUESTION.value,
    ],
    "renewal_confirmation": [
        Intent.CONFIRMED.value,
        "not_renewed",
    ],
    "schedule_callback": [
        Intent.CALLBACK_TIME_PROVIDED.value,
        "no_preference",
        Intent.WANTS_HUMAN.value,
    ],
    "language_switch": [
        "hindi_preferred",
        "english_preferred",
        "hinglish_preferred",
        Intent.UNCLEAR.value,
    ],
    "wrong_number_confirmation": [
        Intent.CONFIRMED.value,
        "not_wrong_number",
    ],
}

# Global intents that can be detected in any state
GLOBAL_INTENTS = [
    Intent.WANTS_HUMAN.value,
    Intent.LANGUAGE_ISSUE.value,
]


class IntentClassifier:
    """
    Intent classification using LLM as executor.

    The classifier returns one of the predefined intents - the LLM
    does NOT make decisions, it only executes the classification task.
    """

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        """
        Initialize the intent classifier.

        Args:
            api_key: OpenAI API key (uses settings if not provided)
            model: Model to use (defaults to gpt-4o-mini for speed)
        """
        settings = get_settings()
        self.api_key = api_key or (settings.openai_api_key.get_secret_value() if settings.openai_api_key else None)
        self.model = model or settings.openai_intent_model

        if not self.api_key:
            raise ValueError("OpenAI API key not configured")

        self.client = AsyncOpenAI(api_key=self.api_key)

    async def classify(
        self,
        utterance: str,
        current_state: str,
        language: str = "en-IN",
        previous_intents: Optional[list[str]] = None,
    ) -> tuple[str, float]:
        """
        Classify user utterance into a predefined intent.

        Args:
            utterance: User's spoken text
            current_state: Current conversation state
            language: Detected language
            previous_intents: List of recent intents for context

        Returns:
            Tuple of (intent_name, confidence_score)
        """
        # Get relevant intents for this state
        relevant_intents = self._get_relevant_intents(current_state)

        # Build classification prompt
        system_prompt = self._build_system_prompt(relevant_intents, current_state, language)
        user_prompt = self._build_user_prompt(utterance, previous_intents)

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=100,
                temperature=0,  # Deterministic
                response_format={"type": "json_object"},
            )

            # Parse response
            result = json.loads(response.choices[0].message.content)
            intent = result.get("intent", Intent.UNCLEAR.value)
            confidence = float(result.get("confidence", 0.5))

            # Validate intent is in allowed list
            if intent not in relevant_intents:
                logger.warning(f"LLM returned invalid intent '{intent}' for state '{current_state}'")
                intent = Intent.UNCLEAR.value
                confidence = min(confidence, 0.5)

            logger.debug(f"Classified '{utterance[:50]}...' as '{intent}' ({confidence:.2f})")
            return intent, confidence

        except Exception as e:
            logger.error(f"Intent classification failed: {e}")
            return Intent.UNCLEAR.value, 0.3

    def _get_relevant_intents(self, state: str) -> list[str]:
        """Get intents relevant to the current state"""
        state_intents = STATE_INTENTS.get(state, [Intent.UNCLEAR.value])
        # Always include global intents
        return list(set(state_intents + GLOBAL_INTENTS))

    def _build_system_prompt(
        self,
        intents: list[str],
        state: str,
        language: str,
    ) -> str:
        """Build the system prompt for classification"""
        intent_descriptions = self._get_intent_descriptions(intents)

        return f"""You are an intent classifier for an Indian motor insurance renewal call.

Current conversation state: {state}
Customer language: {language}

Your task is to classify the customer's response into EXACTLY ONE of these intents:

{intent_descriptions}

Classification rules:
1. If the customer mentions price, premium, cost, or asks "how much" or "kitna" → pricing_question
2. If the customer asks to compare insurers or mentions competitor names → comparison_request
3. If the customer sounds confused, frustrated, or explicitly asks for a person → wants_human
4. If the customer speaks in a language you don't understand well → language_issue
5. If the customer says "haan", "yes", "theek hai", "okay" in response to a question → confirmed or consent_given
6. If the customer says "nahi", "no", "don't want" → not_interested or consent_denied
7. If the customer mentions "already done", "ho gaya", "renewed" → already_renewed
8. If the customer says "call later", "baad mein", "busy" → call_later
9. If the customer gives a time (morning, 5pm, kal, tomorrow) → callback_time_provided
10. If unsure, return "unclear" with low confidence

Respond ONLY with a JSON object in this format:
{{"intent": "<intent_name>", "confidence": <0.0-1.0>}}"""

    def _build_user_prompt(
        self,
        utterance: str,
        previous_intents: Optional[list[str]] = None,
    ) -> str:
        """Build the user prompt with context"""
        prompt = f'Customer said: "{utterance}"'

        if previous_intents:
            prompt += f"\n\nPrevious intents in conversation: {', '.join(previous_intents[-3:])}"

        return prompt

    def _get_intent_descriptions(self, intents: list[str]) -> str:
        """Get descriptions for intents"""
        descriptions = {
            "consent_given": "Customer agrees to continue the call",
            "consent_denied": "Customer does not want to continue or opts out",
            "interested": "Customer shows interest in renewal",
            "not_interested": "Customer is not interested in renewal",
            "call_later": "Customer wants to be called at a different time",
            "already_renewed": "Customer says they already renewed their policy",
            "wrong_number": "Customer indicates this is the wrong number",
            "wants_human": "Customer explicitly asks to speak with a human/agent",
            "language_issue": "Communication problem due to language",
            "pricing_question": "Customer asks about price/premium/cost",
            "comparison_request": "Customer asks to compare insurers",
            "callback_time_provided": "Customer gives a specific time for callback",
            "wants_immediate": "Customer wants to speak to advisor right now",
            "confirmed": "Customer confirms/agrees with what was said",
            "change_time": "Customer wants to change the callback time",
            "cancel": "Customer wants to cancel the callback",
            "no_preference": "Customer has no specific time preference",
            "hindi_preferred": "Customer prefers Hindi",
            "english_preferred": "Customer prefers English",
            "hinglish_preferred": "Customer prefers mixed Hindi-English",
            "not_renewed": "Customer clarifies they haven't renewed yet",
            "not_wrong_number": "Customer confirms this is the correct number",
            "unclear": "Response is unclear or doesn't match any intent",
        }

        lines = []
        for intent in intents:
            desc = descriptions.get(intent, intent)
            lines.append(f"- {intent}: {desc}")

        return "\n".join(lines)


class LocalIntentClassifier:
    """
    Fast local intent classification using pattern matching.

    Used as a first pass before LLM classification to reduce latency
    for common, unambiguous responses.
    """

    # Pattern-based classification for speed
    PATTERNS = {
        Intent.CONSENT_GIVEN.value: [
            r"\b(yes|haan|ji|okay|ok|theek|thik|sure|fine|bol|bolo|batao)\b",
        ],
        Intent.CONSENT_DENIED.value: [
            r"\b(no|nahi|naa|don'?t|not interested|band karo|cut|disconnect)\b",
        ],
        Intent.ALREADY_RENEWED.value: [
            r"\b(already|pehle se|ho gaya|kar liya|renewed|done|hua hai)\b.*\b(renew|insurance|policy)\b",
            r"\b(renew|insurance|policy)\b.*\b(already|pehle se|ho gaya|kar liya)\b",
        ],
        Intent.WANTS_HUMAN.value: [
            r"\b(human|person|agent|someone|kisi se|insaan|real person|manager)\b",
            r"\b(talk to|speak to|connect|baat karo|baat karni)\b.*\b(someone|agent|person)\b",
        ],
        Intent.PRICING_QUESTION.value: [
            r"\b(price|premium|cost|kitna|rate|amount|paisa|rupee|rs)\b",
            r"\b(how much|kitna lagega|kya hoga)\b",
        ],
        Intent.WRONG_NUMBER.value: [
            r"\b(wrong number|galat number|not me|main nahi|koi aur)\b",
        ],
    }

    def classify(self, utterance: str) -> Optional[tuple[str, float]]:
        """
        Try to classify using patterns for speed.

        Returns None if no confident match, allowing fallback to LLM.
        """
        import re

        utterance_lower = utterance.lower()

        for intent, patterns in self.PATTERNS.items():
            for pattern in patterns:
                if re.search(pattern, utterance_lower, re.IGNORECASE):
                    return intent, 0.85

        return None


# Singleton instances
_intent_classifier: Optional[IntentClassifier] = None
_local_classifier = LocalIntentClassifier()


async def classify_intent(
    utterance: str,
    current_state: str,
    language: str = "en-IN",
    previous_intents: Optional[list[str]] = None,
    use_local_first: bool = True,
) -> tuple[str, float]:
    """
    Classify an utterance into an intent.

    Args:
        utterance: User's spoken text
        current_state: Current conversation state
        language: Detected language
        previous_intents: Recent intents for context
        use_local_first: Try local patterns before LLM

    Returns:
        Tuple of (intent, confidence)
    """
    global _intent_classifier

    # Try local classification first for speed
    if use_local_first:
        local_result = _local_classifier.classify(utterance)
        if local_result:
            intent, confidence = local_result
            # Verify intent is valid for state
            valid_intents = STATE_INTENTS.get(current_state, []) + GLOBAL_INTENTS
            if intent in valid_intents:
                return local_result

    # Fall back to LLM classification
    if _intent_classifier is None:
        _intent_classifier = IntentClassifier()

    return await _intent_classifier.classify(
        utterance, current_state, language, previous_intents
    )
