"""Topic blocking for prohibited conversation topics"""
import logging
import re
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class BlockedTopicResult:
    """Result of a blocked topic check"""
    blocked: bool
    topic_name: Optional[str] = None
    action: str = "redirect"  # 'redirect', 'escalate', 'block'
    redirect_response_key: Optional[str] = None
    matched_pattern: Optional[str] = None


class TopicBlocker:
    """
    Blocks conversations about forbidden topics.

    Uses keyword matching and regex patterns to detect prohibited topics
    like premium quoting, insurer comparisons, claims handling, etc.
    """

    def __init__(self, blocked_topics: list[dict]):
        """
        Initialize the topic blocker.

        Args:
            blocked_topics: List of topic configurations from YAML
        """
        self.topics = blocked_topics
        self._compile_patterns()

    def _compile_patterns(self) -> None:
        """Compile all topic patterns for efficient matching"""
        self.compiled_topics = []

        for topic in self.topics:
            patterns = []

            # Compile keyword patterns (word boundary matching)
            for keyword in topic.get("keywords", []):
                # Handle multi-word keywords
                escaped = re.escape(keyword)
                pattern = re.compile(rf"\b{escaped}\b", re.IGNORECASE)
                patterns.append(pattern)

            # Compile regex patterns
            for regex in topic.get("regex_patterns", []):
                try:
                    pattern = re.compile(regex, re.IGNORECASE)
                    patterns.append(pattern)
                except re.error as e:
                    logger.error(f"Invalid regex pattern in topic '{topic.get('topic_name')}': {regex} - {e}")

            self.compiled_topics.append({
                "name": topic.get("topic_name"),
                "patterns": patterns,
                "action": topic.get("block_action", "redirect"),
                "redirect_response_key": topic.get("redirect_response_key"),
                "is_active": topic.get("is_active", True),
            })

        logger.info(f"TopicBlocker initialized with {len(self.compiled_topics)} topics")

    async def check(self, text: str) -> BlockedTopicResult:
        """
        Check if text contains any blocked topics.

        Args:
            text: Text to check (user input or response)

        Returns:
            BlockedTopicResult indicating if topic was blocked
        """
        if not text:
            return BlockedTopicResult(blocked=False)

        for topic in self.compiled_topics:
            if not topic["is_active"]:
                continue

            for pattern in topic["patterns"]:
                match = pattern.search(text)
                if match:
                    logger.debug(
                        f"Blocked topic '{topic['name']}' detected: "
                        f"matched '{match.group()}' with pattern"
                    )
                    return BlockedTopicResult(
                        blocked=True,
                        topic_name=topic["name"],
                        action=topic["action"],
                        redirect_response_key=topic.get("redirect_response_key"),
                        matched_pattern=match.group(),
                    )

        return BlockedTopicResult(blocked=False)

    def add_topic(
        self,
        topic_name: str,
        keywords: list[str],
        regex_patterns: Optional[list[str]] = None,
        action: str = "redirect",
        redirect_response_key: Optional[str] = None,
    ) -> None:
        """
        Dynamically add a blocked topic.

        Args:
            topic_name: Name of the topic
            keywords: List of keywords to match
            regex_patterns: Optional regex patterns
            action: Action to take ('redirect', 'escalate', 'block')
            redirect_response_key: Key for redirect response
        """
        patterns = []

        for keyword in keywords:
            escaped = re.escape(keyword)
            pattern = re.compile(rf"\b{escaped}\b", re.IGNORECASE)
            patterns.append(pattern)

        if regex_patterns:
            for regex in regex_patterns:
                try:
                    patterns.append(re.compile(regex, re.IGNORECASE))
                except re.error as e:
                    logger.error(f"Invalid regex pattern: {regex} - {e}")

        self.compiled_topics.append({
            "name": topic_name,
            "patterns": patterns,
            "action": action,
            "redirect_response_key": redirect_response_key,
            "is_active": True,
        })

        logger.info(f"Added blocked topic: {topic_name}")

    def remove_topic(self, topic_name: str) -> bool:
        """
        Remove a blocked topic by name.

        Args:
            topic_name: Name of the topic to remove

        Returns:
            True if topic was found and removed
        """
        for i, topic in enumerate(self.compiled_topics):
            if topic["name"] == topic_name:
                del self.compiled_topics[i]
                logger.info(f"Removed blocked topic: {topic_name}")
                return True
        return False

    def set_topic_active(self, topic_name: str, is_active: bool) -> bool:
        """
        Enable or disable a blocked topic.

        Args:
            topic_name: Name of the topic
            is_active: Whether to enable or disable

        Returns:
            True if topic was found
        """
        for topic in self.compiled_topics:
            if topic["name"] == topic_name:
                topic["is_active"] = is_active
                status = "enabled" if is_active else "disabled"
                logger.info(f"Blocked topic '{topic_name}' {status}")
                return True
        return False

    def get_active_topics(self) -> list[str]:
        """Get list of active blocked topic names"""
        return [t["name"] for t in self.compiled_topics if t["is_active"]]
