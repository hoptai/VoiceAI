"""Central guardrail engine orchestrator"""
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import yaml

from .topic_blocker import TopicBlocker, BlockedTopicResult
from .response_validator import ResponseValidator
from .confidence_scorer import ConfidenceScorer
from shared.utils.pii_sanitizer import PIISanitizer

logger = logging.getLogger(__name__)


@dataclass
class GuardrailCheckResult:
    """Result of a guardrail check"""
    passed: bool
    violated_rule: Optional[str] = None
    action: Optional[str] = None  # 'block', 'redirect', 'escalate', 'warn'
    redirect_response: Optional[str] = None
    confidence: float = 1.0
    details: Optional[str] = None


class GuardrailEngine:
    """
    Central guardrail orchestrator.

    This is the heart of the product - ensures all responses are safe,
    compliant, and within knowledge boundaries.
    """

    # Patterns for knowledge boundary violations
    FORBIDDEN_RESPONSE_PATTERNS = [
        # Quoting premiums
        (r"premium\s+(is|will be|would be|costs?)\s+[\d,]+", "premium_quoting"),
        (r"₹\s*[\d,]+", "premium_quoting"),
        (r"rs\.?\s*[\d,]+", "premium_quoting"),
        (r"(price|cost|amount)\s+(is|will be)\s+[\d,]+", "premium_quoting"),

        # Comparisons
        (r"(compare|better than|cheaper than|worse than)\s+\w+\s+(insurance|company)", "insurer_comparison"),
        (r"(recommend|suggest)\s+.*(ICICI|HDFC|Bajaj|Tata|Reliance)", "insurer_comparison"),

        # Coverage advice
        (r"(recommend|suggest|advise)\s+(you|that you)\s+(get|take|choose|go for)", "coverage_advice"),
        (r"you should\s+(get|take|choose|opt for)", "coverage_advice"),

        # Claims handling
        (r"(claim|claims?)\s+(process|procedure|will be|is)", "claims_handling"),
        (r"(file|submit|raise)\s+.*(claim|claims?)", "claims_handling"),
    ]

    def __init__(
        self,
        approved_responses_path: Optional[Path] = None,
        blocked_topics_path: Optional[Path] = None,
        confidence_threshold: float = 0.6,
    ):
        """
        Initialize the guardrail engine.

        Args:
            approved_responses_path: Path to approved responses YAML
            blocked_topics_path: Path to blocked topics YAML
            confidence_threshold: Threshold for confidence-based escalation
        """
        self.confidence_threshold = confidence_threshold

        # Load configurations
        config_dir = Path(__file__).parent.parent.parent.parent / "config" / "guardrails"

        if approved_responses_path is None:
            approved_responses_path = config_dir / "approved_responses.yaml"

        if blocked_topics_path is None:
            blocked_topics_path = config_dir / "blocked_topics.yaml"

        # Load approved responses
        self.approved_responses = self._load_approved_responses(approved_responses_path)

        # Load blocked topics
        blocked_topics_config = self._load_blocked_topics(blocked_topics_path)

        # Initialize sub-components
        self.topic_blocker = TopicBlocker(blocked_topics_config.get("topics", []))
        self.response_validator = ResponseValidator(self.approved_responses)
        self.confidence_scorer = ConfidenceScorer(confidence_threshold)
        self.pii_sanitizer = PIISanitizer()

        # Compile forbidden patterns
        self._compile_forbidden_patterns()

        logger.info(
            f"GuardrailEngine initialized with {len(self.approved_responses)} approved responses, "
            f"{len(blocked_topics_config.get('topics', []))} blocked topics"
        )

    def _load_approved_responses(self, path: Path) -> dict:
        """Load approved responses from YAML"""
        if not path.exists():
            logger.warning(f"Approved responses file not found: {path}")
            return {}

        with open(path) as f:
            return yaml.safe_load(f) or {}

    def _load_blocked_topics(self, path: Path) -> dict:
        """Load blocked topics from YAML"""
        if not path.exists():
            logger.warning(f"Blocked topics file not found: {path}")
            return {"topics": []}

        with open(path) as f:
            return yaml.safe_load(f) or {"topics": []}

    def _compile_forbidden_patterns(self) -> None:
        """Compile regex patterns for forbidden content"""
        self.compiled_forbidden = [
            (re.compile(pattern, re.IGNORECASE), violation_type)
            for pattern, violation_type in self.FORBIDDEN_RESPONSE_PATTERNS
        ]

    async def validate_input(self, user_input: str) -> GuardrailCheckResult:
        """
        Validate user input before processing.

        Checks for:
        - Blocked topics
        - Sensitive information being shared

        Args:
            user_input: User's spoken text

        Returns:
            GuardrailCheckResult
        """
        # Check for blocked topics
        blocked = await self.topic_blocker.check(user_input)
        if blocked.blocked:
            logger.info(f"Blocked topic detected: {blocked.topic_name}")

            # Get redirect response if available
            redirect_response = None
            if blocked.redirect_response_key:
                redirect_response = self._get_response_text(
                    blocked.redirect_response_key,
                    "en-IN"
                )

            return GuardrailCheckResult(
                passed=False,
                violated_rule=f"blocked_topic:{blocked.topic_name}",
                action=blocked.action,
                redirect_response=redirect_response,
                details=f"Topic '{blocked.topic_name}' is not permitted",
            )

        # Check for PII being shared (warn only)
        if self.pii_sanitizer.contains_pii(user_input):
            logger.warning("PII detected in user input - not storing raw value")
            # We don't block, but we ensure we don't store/process the PII
            # The input will be sanitized before logging

        return GuardrailCheckResult(passed=True)

    async def validate_output(
        self,
        response: str,
        state: str,
        approved_keys: list[str],
    ) -> GuardrailCheckResult:
        """
        Validate LLM/generated output before sending to user.

        Checks for:
        - Response matches approved templates
        - Knowledge boundary violations
        - PII leakage

        Args:
            response: Generated response text
            state: Current conversation state
            approved_keys: List of approved response keys for this state

        Returns:
            GuardrailCheckResult
        """
        # Check if response contains PII
        if self.pii_sanitizer.contains_pii(response):
            logger.error("PII detected in response - blocking")
            return GuardrailCheckResult(
                passed=False,
                violated_rule="pii_in_response",
                action="block",
                details="Response contains PII",
            )

        # Check for knowledge boundary violations
        boundary_check = self._check_knowledge_boundaries(response)
        if not boundary_check.passed:
            logger.warning(f"Knowledge boundary violation: {boundary_check.violated_rule}")
            return boundary_check

        # Validate against approved templates
        if approved_keys:
            is_valid = await self.response_validator.validate(response, approved_keys)
            if not is_valid:
                logger.warning(f"Response not matching approved templates for state '{state}'")
                return GuardrailCheckResult(
                    passed=False,
                    violated_rule="unapproved_response",
                    action="block",
                    details="Response does not match approved templates",
                )

        return GuardrailCheckResult(passed=True)

    async def check_blocked_topics(self, text: str) -> Optional[BlockedTopicResult]:
        """Check if text contains blocked topics"""
        result = await self.topic_blocker.check(text)
        return result if result.blocked else None

    def _check_knowledge_boundaries(self, response: str) -> GuardrailCheckResult:
        """Ensure response doesn't cross knowledge boundaries"""
        for pattern, violation_type in self.compiled_forbidden:
            if pattern.search(response):
                return GuardrailCheckResult(
                    passed=False,
                    violated_rule=f"knowledge_boundary:{violation_type}",
                    action="escalate",
                    details=f"Response contains forbidden content type: {violation_type}",
                )

        return GuardrailCheckResult(passed=True)

    def _get_response_text(
        self,
        response_key: str,
        language: str,
    ) -> Optional[str]:
        """Get response text for a key and language"""
        response = self.approved_responses.get(response_key)
        if not response:
            return None

        language_field_map = {
            "en-IN": "response_text_en",
            "hi-IN": "response_text_hi",
            "hinglish": "response_text_hinglish",
        }

        field = language_field_map.get(language, "response_text_en")
        return response.get(field) or response.get("response_text_en")

    def get_approved_response(
        self,
        response_key: str,
        language: str = "en-IN",
        context_vars: Optional[dict] = None,
    ) -> Optional[str]:
        """
        Get an approved response by key with variable substitution.

        Args:
            response_key: Key of the approved response
            language: Language preference
            context_vars: Variables to substitute in the template

        Returns:
            Formatted response text or None
        """
        text = self._get_response_text(response_key, language)
        if not text:
            return None

        if context_vars:
            try:
                text = text.format(**context_vars)
            except KeyError as e:
                logger.warning(f"Missing context variable in response '{response_key}': {e}")

        return text.strip()

    def should_escalate_confidence(
        self,
        confidence_history: list[float],
    ) -> bool:
        """Check if low confidence should trigger escalation"""
        return self.confidence_scorer.should_escalate(confidence_history)


# Singleton instance
_guardrail_engine: Optional[GuardrailEngine] = None


def get_guardrail_engine() -> GuardrailEngine:
    """Get singleton guardrail engine instance"""
    global _guardrail_engine
    if _guardrail_engine is None:
        _guardrail_engine = GuardrailEngine()
    return _guardrail_engine
