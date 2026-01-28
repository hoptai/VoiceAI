"""Response validation against approved templates"""
import logging
import re
from difflib import SequenceMatcher
from typing import Optional

logger = logging.getLogger(__name__)


class ResponseValidator:
    """
    Validates LLM responses against approved templates.

    Ensures that all responses sent to users come from pre-approved
    templates, preventing hallucination and off-script responses.
    """

    # Similarity threshold for fuzzy matching
    SIMILARITY_THRESHOLD = 0.75

    def __init__(self, approved_responses: dict):
        """
        Initialize the response validator.

        Args:
            approved_responses: Dictionary of approved response templates
        """
        self.approved = approved_responses
        self._build_response_index()

    def _build_response_index(self) -> None:
        """Build an index of normalized response texts for fast lookup"""
        self.response_index = {}

        for key, response in self.approved.items():
            for lang_field in ["response_text_en", "response_text_hi", "response_text_hinglish"]:
                text = response.get(lang_field)
                if text:
                    # Normalize the text for comparison
                    normalized = self._normalize_text(text)
                    self.response_index[normalized] = key

    def _normalize_text(self, text: str) -> str:
        """Normalize text for comparison"""
        # Remove template variables
        text = re.sub(r'\{[^}]+\}', '', text)
        # Lowercase
        text = text.lower()
        # Remove extra whitespace
        text = ' '.join(text.split())
        # Remove punctuation
        text = re.sub(r'[^\w\s]', '', text)
        return text

    async def validate(
        self,
        response: str,
        approved_keys: list[str],
        strict: bool = False,
    ) -> bool:
        """
        Validate a response against approved templates.

        Args:
            response: Response text to validate
            approved_keys: List of approved response keys for context
            strict: If True, require exact match; if False, use fuzzy matching

        Returns:
            True if response is valid
        """
        if not response or not approved_keys:
            return False

        normalized_response = self._normalize_text(response)

        # Check against specific approved keys first
        for key in approved_keys:
            if key in self.approved:
                for lang_field in ["response_text_en", "response_text_hi", "response_text_hinglish"]:
                    template = self.approved[key].get(lang_field)
                    if template:
                        normalized_template = self._normalize_text(template)

                        if strict:
                            # Exact match (after normalization)
                            if normalized_response == normalized_template:
                                return True
                        else:
                            # Fuzzy match
                            similarity = self._calculate_similarity(
                                normalized_response,
                                normalized_template
                            )
                            if similarity >= self.SIMILARITY_THRESHOLD:
                                logger.debug(
                                    f"Response matched template '{key}' "
                                    f"with {similarity:.2%} similarity"
                                )
                                return True

        # Check against all approved responses (fallback)
        if not strict:
            for normalized_template in self.response_index:
                similarity = self._calculate_similarity(
                    normalized_response,
                    normalized_template
                )
                if similarity >= self.SIMILARITY_THRESHOLD:
                    matched_key = self.response_index[normalized_template]
                    logger.debug(
                        f"Response matched template '{matched_key}' "
                        f"with {similarity:.2%} similarity (fallback)"
                    )
                    return True

        logger.warning(f"Response did not match any approved template")
        return False

    def _calculate_similarity(self, text1: str, text2: str) -> float:
        """
        Calculate semantic similarity between two texts.

        Uses SequenceMatcher for basic similarity.
        In production, could use sentence embeddings for better accuracy.
        """
        # Use SequenceMatcher for ratio
        ratio = SequenceMatcher(None, text1, text2).ratio()

        # Also check word overlap (Jaccard similarity)
        words1 = set(text1.split())
        words2 = set(text2.split())

        if not words1 or not words2:
            return ratio

        intersection = words1 & words2
        union = words1 | words2
        jaccard = len(intersection) / len(union)

        # Combine both metrics
        combined = (ratio + jaccard) / 2

        return combined

    def get_closest_template(
        self,
        response: str,
        approved_keys: Optional[list[str]] = None,
    ) -> tuple[Optional[str], float]:
        """
        Find the closest matching approved template.

        Args:
            response: Response text to match
            approved_keys: Optional list of keys to restrict search

        Returns:
            Tuple of (template_key, similarity_score)
        """
        normalized_response = self._normalize_text(response)
        best_match = None
        best_similarity = 0.0

        templates_to_check = {}

        if approved_keys:
            for key in approved_keys:
                if key in self.approved:
                    templates_to_check[key] = self.approved[key]
        else:
            templates_to_check = self.approved

        for key, response_data in templates_to_check.items():
            for lang_field in ["response_text_en", "response_text_hi", "response_text_hinglish"]:
                template = response_data.get(lang_field)
                if template:
                    normalized_template = self._normalize_text(template)
                    similarity = self._calculate_similarity(
                        normalized_response,
                        normalized_template
                    )

                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_match = key

        return best_match, best_similarity

    def extract_key_phrases(self, template_key: str) -> list[str]:
        """
        Extract key phrases from an approved template.

        Useful for checking if a response contains required elements.
        """
        response = self.approved.get(template_key)
        if not response:
            return []

        text = response.get("response_text_en", "")

        # Extract sentences
        sentences = re.split(r'[.!?]', text)

        # Filter short sentences and normalize
        key_phrases = [
            s.strip().lower()
            for s in sentences
            if len(s.strip()) > 10
        ]

        return key_phrases
