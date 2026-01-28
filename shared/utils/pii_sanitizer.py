"""PII sanitization for logs and prompts"""
import re
from typing import Dict, List, Pattern


class PIISanitizer:
    """Sanitizes PII from text for logging and prompts"""

    # Pattern definitions for Indian PII
    PATTERNS: Dict[str, Pattern] = {
        "phone": re.compile(r"\b[6-9]\d{9}\b"),  # Indian mobile numbers
        "email": re.compile(r"\b[\w.-]+@[\w.-]+\.\w+\b", re.IGNORECASE),
        "aadhaar": re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),  # Aadhaar number
        "pan": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),  # PAN card
        "account": re.compile(r"\b\d{9,18}\b"),  # Bank account numbers
        "vehicle": re.compile(r"\b[A-Z]{2}\s?\d{1,2}\s?[A-Z]{1,3}\s?\d{1,4}\b"),  # Vehicle registration
        "pincode": re.compile(r"\b[1-9]\d{5}\b"),  # Indian PIN codes
    }

    # Additional patterns for sensitive insurance data
    INSURANCE_PATTERNS: Dict[str, Pattern] = {
        "policy_number": re.compile(r"\b[A-Z]{2,4}[/-]?\d{6,12}\b"),  # Policy numbers
        "claim_number": re.compile(r"\b(CLM|CLAIM)[/-]?\d{6,12}\b", re.IGNORECASE),
    }

    def __init__(self, include_insurance_patterns: bool = True):
        """Initialize sanitizer with optional insurance-specific patterns"""
        self.patterns = dict(self.PATTERNS)
        if include_insurance_patterns:
            self.patterns.update(self.INSURANCE_PATTERNS)

    def sanitize(self, text: str) -> str:
        """Replace PII with placeholders"""
        if not text:
            return text

        result = text
        for pii_type, pattern in self.patterns.items():
            result = pattern.sub(f"[{pii_type.upper()}_REDACTED]", result)
        return result

    def contains_pii(self, text: str) -> bool:
        """Check if text contains any PII patterns"""
        if not text:
            return False

        for pattern in self.patterns.values():
            if pattern.search(text):
                return True
        return False

    def find_pii(self, text: str) -> List[Dict[str, str]]:
        """Find all PII in text and return list of matches with types"""
        if not text:
            return []

        findings = []
        for pii_type, pattern in self.patterns.items():
            for match in pattern.finditer(text):
                findings.append({
                    "type": pii_type,
                    "value": match.group(),
                    "start": match.start(),
                    "end": match.end(),
                })
        return sorted(findings, key=lambda x: x["start"])

    def mask_pii(self, text: str, mask_char: str = "*", visible_chars: int = 4) -> str:
        """Mask PII while keeping some characters visible"""
        if not text:
            return text

        result = text
        for pii_type, pattern in self.patterns.items():
            for match in pattern.finditer(text):
                value = match.group()
                if len(value) > visible_chars * 2:
                    masked = value[:visible_chars] + mask_char * (len(value) - visible_chars * 2) + value[-visible_chars:]
                else:
                    masked = mask_char * len(value)
                result = result.replace(value, masked, 1)
        return result


# Singleton instance
_sanitizer: PIISanitizer | None = None


def get_sanitizer() -> PIISanitizer:
    """Get singleton sanitizer instance"""
    global _sanitizer
    if _sanitizer is None:
        _sanitizer = PIISanitizer()
    return _sanitizer


def sanitize_text(text: str) -> str:
    """Convenience function to sanitize text"""
    return get_sanitizer().sanitize(text)


def contains_pii(text: str) -> bool:
    """Convenience function to check for PII"""
    return get_sanitizer().contains_pii(text)
