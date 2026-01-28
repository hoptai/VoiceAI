"""Confidence scoring and escalation logic"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class ConfidenceScorer:
    """
    Tracks and scores conversation confidence.

    Monitors confidence scores across turns and determines
    when escalation to a human is warranted.
    """

    def __init__(
        self,
        threshold: float = 0.6,
        window_size: int = 3,
        min_turns_for_escalation: int = 3,
    ):
        """
        Initialize the confidence scorer.

        Args:
            threshold: Confidence threshold below which is considered "low"
            window_size: Number of consecutive turns to check for escalation
            min_turns_for_escalation: Minimum turns before escalation can trigger
        """
        self.threshold = threshold
        self.window_size = window_size
        self.min_turns = min_turns_for_escalation

    def should_escalate(self, confidence_history: list[float]) -> bool:
        """
        Determine if low confidence should trigger escalation.

        Escalation is triggered when the last `window_size` confidence
        scores are all below the threshold.

        Args:
            confidence_history: List of confidence scores from the conversation

        Returns:
            True if escalation should be triggered
        """
        if len(confidence_history) < self.min_turns:
            return False

        if len(confidence_history) < self.window_size:
            return False

        recent = confidence_history[-self.window_size:]

        if all(c < self.threshold for c in recent):
            avg = sum(recent) / len(recent)
            logger.info(
                f"Low confidence escalation triggered: "
                f"last {self.window_size} scores below {self.threshold} "
                f"(avg: {avg:.2f})"
            )
            return True

        return False

    def get_average_confidence(self, history: list[float]) -> float:
        """Calculate average confidence across all turns"""
        if not history:
            return 0.0
        return sum(history) / len(history)

    def get_recent_average(
        self,
        history: list[float],
        n: Optional[int] = None,
    ) -> float:
        """Calculate average confidence for recent turns"""
        if not history:
            return 0.0

        n = n or self.window_size
        recent = history[-n:] if len(history) >= n else history

        return sum(recent) / len(recent)

    def get_min_confidence(self, history: list[float]) -> float:
        """Get minimum confidence score"""
        if not history:
            return 0.0
        return min(history)

    def get_confidence_trend(self, history: list[float]) -> str:
        """
        Determine the confidence trend.

        Returns:
            'improving', 'declining', 'stable', or 'insufficient_data'
        """
        if len(history) < 3:
            return "insufficient_data"

        # Compare first half average to second half average
        mid = len(history) // 2
        first_half_avg = sum(history[:mid]) / mid
        second_half_avg = sum(history[mid:]) / (len(history) - mid)

        diff = second_half_avg - first_half_avg

        if diff > 0.1:
            return "improving"
        elif diff < -0.1:
            return "declining"
        else:
            return "stable"

    def calculate_escalation_risk(self, history: list[float]) -> float:
        """
        Calculate risk score for escalation (0-1).

        Higher score indicates higher likelihood of needing escalation.
        """
        if not history:
            return 0.0

        # Factors contributing to risk
        factors = []

        # Factor 1: Average confidence
        avg = self.get_average_confidence(history)
        avg_risk = max(0, 1 - (avg / self.threshold)) if avg < self.threshold else 0
        factors.append(avg_risk * 0.3)

        # Factor 2: Recent confidence
        recent_avg = self.get_recent_average(history, self.window_size)
        recent_risk = max(0, 1 - (recent_avg / self.threshold)) if recent_avg < self.threshold else 0
        factors.append(recent_risk * 0.4)

        # Factor 3: Trend
        trend = self.get_confidence_trend(history)
        trend_risk = 0.3 if trend == "declining" else (0.1 if trend == "stable" else 0)
        factors.append(trend_risk)

        # Factor 4: Consecutive low scores
        consecutive_low = 0
        for score in reversed(history):
            if score < self.threshold:
                consecutive_low += 1
            else:
                break

        consecutive_risk = min(1.0, consecutive_low / self.window_size) * 0.2
        factors.append(consecutive_risk)

        return min(1.0, sum(factors))

    def get_metrics(self, history: list[float]) -> dict:
        """
        Get comprehensive confidence metrics.

        Returns:
            Dictionary with various confidence metrics
        """
        if not history:
            return {
                "average": 0.0,
                "recent_average": 0.0,
                "minimum": 0.0,
                "trend": "insufficient_data",
                "escalation_risk": 0.0,
                "total_turns": 0,
                "low_confidence_turns": 0,
            }

        return {
            "average": self.get_average_confidence(history),
            "recent_average": self.get_recent_average(history),
            "minimum": self.get_min_confidence(history),
            "trend": self.get_confidence_trend(history),
            "escalation_risk": self.calculate_escalation_risk(history),
            "total_turns": len(history),
            "low_confidence_turns": sum(1 for c in history if c < self.threshold),
        }
