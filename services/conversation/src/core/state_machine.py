"""State machine implementation for conversation flow control"""
import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from shared.models.enums import CallOutcome, TurnComplexity

logger = logging.getLogger(__name__)


class TransitionType(str, Enum):
    """Type of state transition trigger"""
    INTENT = "on_intent"
    TIMEOUT = "on_timeout"
    MAX_RETRIES = "on_max_retries_exceeded"
    COMPLETE = "on_complete"
    TRANSFER_SUCCESS = "on_transfer_success"
    TRANSFER_FAILED = "on_transfer_failed"


@dataclass
class Transition:
    """Represents a state transition"""
    type: TransitionType
    condition: str  # intent name, timeout seconds, etc.
    to_state: str
    action: Optional[str] = None
    escalation_reason: Optional[str] = None
    max_retries: int = 0


@dataclass
class State:
    """Represents a conversation state"""
    name: str
    description: str
    entry_action: Optional[str] = None
    approved_responses: list[str] = field(default_factory=list)
    context_vars: list[str] = field(default_factory=list)
    transitions: list[Transition] = field(default_factory=list)
    is_terminal: bool = False
    outcome: Optional[CallOutcome] = None
    max_attempts: int = 1
    timeout_seconds: int = 30
    complexity: TurnComplexity = TurnComplexity.COMPLEX


@dataclass
class ConversationContext:
    """Context maintained throughout a conversation"""
    call_id: str
    contact_id: str
    campaign_id: str
    current_state: str = ""
    previous_state: Optional[str] = None
    state_history: list[dict] = field(default_factory=list)
    retry_counts: dict[str, int] = field(default_factory=dict)
    context_vars: dict[str, Any] = field(default_factory=dict)
    language: str = "en-IN"
    start_time: datetime = field(default_factory=datetime.utcnow)
    last_intent: Optional[str] = None
    last_confidence: float = 0.0
    consecutive_low_confidence: int = 0
    total_turns: int = 0
    escalation_reason: Optional[str] = None

    def add_to_history(self, state: str, intent: Optional[str] = None) -> None:
        """Add a state transition to history"""
        self.state_history.append({
            "state": state,
            "timestamp": datetime.utcnow().isoformat(),
            "intent": intent,
            "turn": self.total_turns,
        })

    def get_retry_count(self, state: str) -> int:
        """Get retry count for a state"""
        return self.retry_counts.get(state, 0)

    def increment_retry(self, state: str) -> int:
        """Increment retry count and return new value"""
        self.retry_counts[state] = self.retry_counts.get(state, 0) + 1
        return self.retry_counts[state]


@dataclass
class TransitionResult:
    """Result of a state transition"""
    new_state: str
    response_keys: list[str]
    action: Optional[str] = None
    is_terminal: bool = False
    outcome: Optional[CallOutcome] = None
    escalation_reason: Optional[str] = None
    complexity: TurnComplexity = TurnComplexity.COMPLEX


class StateMachine:
    """
    Finite State Machine for conversation flow control.

    The state machine is deterministic - the LLM is used only as an executor
    to fill in approved response templates, not as a decision maker.
    """

    def __init__(self, flow_config: dict):
        """
        Initialize state machine from flow configuration.

        Args:
            flow_config: Parsed YAML flow configuration
        """
        self.name = flow_config.get("name", "unknown")
        self.version = flow_config.get("version", "1.0")
        self.initial_state = flow_config.get("initial_state", "greeting")
        self.timeout_seconds = flow_config.get("timeout_seconds", 180)

        # Parse states
        self.states: dict[str, State] = self._parse_states(flow_config)

        # Parse global triggers
        self.global_triggers = flow_config.get("global_triggers", [])

        # Parse complexity routing
        complexity_config = flow_config.get("complexity_routing", {})
        self.simple_states = set(complexity_config.get("simple_states", []))
        self.complex_states = set(complexity_config.get("complex_states", []))

        logger.info(f"Loaded state machine '{self.name}' v{self.version} with {len(self.states)} states")

    def _parse_states(self, config: dict) -> dict[str, State]:
        """Parse state configuration into State objects"""
        states = {}

        for state_name, state_config in config.get("states", {}).items():
            transitions = []

            for t in state_config.get("transitions", []):
                trans_type, condition = self._parse_transition_trigger(t)
                transitions.append(Transition(
                    type=trans_type,
                    condition=condition,
                    to_state=t.get("to_state", ""),
                    action=t.get("action"),
                    escalation_reason=t.get("escalation_reason"),
                    max_retries=t.get("max_retries", 0),
                ))

            # Parse outcome if present
            outcome = None
            if state_config.get("outcome"):
                try:
                    outcome = CallOutcome(state_config["outcome"])
                except ValueError:
                    logger.warning(f"Unknown outcome '{state_config['outcome']}' for state {state_name}")

            # Parse complexity
            complexity_str = state_config.get("complexity", "complex")
            complexity = TurnComplexity.SIMPLE if complexity_str == "simple" else TurnComplexity.COMPLEX

            states[state_name] = State(
                name=state_name,
                description=state_config.get("description", ""),
                entry_action=state_config.get("entry_action"),
                approved_responses=state_config.get("approved_responses", []),
                context_vars=state_config.get("context_vars", []),
                transitions=transitions,
                is_terminal=state_config.get("is_terminal", False),
                outcome=outcome,
                max_attempts=state_config.get("max_attempts", 1),
                timeout_seconds=state_config.get("timeout_seconds", 30),
                complexity=complexity,
            )

        return states

    def _parse_transition_trigger(self, transition: dict) -> tuple[TransitionType, str]:
        """Parse transition trigger type and condition"""
        if "on_intent" in transition:
            return TransitionType.INTENT, transition["on_intent"]
        elif "on_timeout" in transition:
            return TransitionType.TIMEOUT, str(transition["on_timeout"])
        elif "on_max_retries_exceeded" in transition:
            return TransitionType.MAX_RETRIES, ""
        elif "on_complete" in transition:
            return TransitionType.COMPLETE, ""
        elif "on_transfer_success" in transition:
            return TransitionType.TRANSFER_SUCCESS, ""
        elif "on_transfer_failed" in transition:
            return TransitionType.TRANSFER_FAILED, ""
        else:
            # Default to intent-based
            return TransitionType.INTENT, "unclear"

    def start(self, context: ConversationContext) -> TransitionResult:
        """
        Start the state machine and return initial state result.

        Args:
            context: Conversation context

        Returns:
            TransitionResult with initial state info
        """
        context.current_state = self.initial_state
        state = self.states.get(self.initial_state)

        if not state:
            raise ValueError(f"Initial state '{self.initial_state}' not found")

        context.add_to_history(self.initial_state)

        return TransitionResult(
            new_state=self.initial_state,
            response_keys=state.approved_responses,
            action=state.entry_action,
            is_terminal=state.is_terminal,
            outcome=state.outcome,
            complexity=self._get_complexity(self.initial_state),
        )

    def process_intent(
        self,
        context: ConversationContext,
        intent: str,
        confidence: float,
    ) -> TransitionResult:
        """
        Process a detected intent and return the transition result.

        Args:
            context: Current conversation context
            intent: Detected intent
            confidence: Confidence score (0-1)

        Returns:
            TransitionResult with new state and response info
        """
        context.total_turns += 1
        context.last_intent = intent
        context.last_confidence = confidence

        current_state = self.states.get(context.current_state)
        if not current_state:
            logger.error(f"Unknown current state: {context.current_state}")
            return self._fallback_result(context)

        # Find matching transition
        transition = self._find_transition(current_state, intent, context)

        if transition:
            return self._execute_transition(context, transition)

        # No matching transition - stay in current state with clarification
        logger.debug(f"No transition for intent '{intent}' in state '{context.current_state}'")
        return TransitionResult(
            new_state=context.current_state,
            response_keys=["safe_fallback"],
            complexity=self._get_complexity(context.current_state),
        )

    def _find_transition(
        self,
        state: State,
        intent: str,
        context: ConversationContext,
    ) -> Optional[Transition]:
        """Find the appropriate transition for an intent"""
        for transition in state.transitions:
            if transition.type == TransitionType.INTENT and transition.condition == intent:
                # Check retry limits
                if transition.max_retries > 0:
                    retry_key = f"{state.name}_{intent}"
                    current_retries = context.get_retry_count(retry_key)

                    if current_retries >= transition.max_retries:
                        # Find max retries exceeded transition
                        for t in state.transitions:
                            if t.type == TransitionType.MAX_RETRIES:
                                return t
                        continue

                    context.increment_retry(retry_key)

                return transition

        return None

    def _execute_transition(
        self,
        context: ConversationContext,
        transition: Transition,
    ) -> TransitionResult:
        """Execute a state transition"""
        context.previous_state = context.current_state
        context.current_state = transition.to_state

        new_state = self.states.get(transition.to_state)
        if not new_state:
            logger.error(f"Transition to unknown state: {transition.to_state}")
            return self._fallback_result(context)

        context.add_to_history(transition.to_state, context.last_intent)

        if transition.escalation_reason:
            context.escalation_reason = transition.escalation_reason

        return TransitionResult(
            new_state=transition.to_state,
            response_keys=new_state.approved_responses,
            action=transition.action or new_state.entry_action,
            is_terminal=new_state.is_terminal,
            outcome=new_state.outcome,
            escalation_reason=transition.escalation_reason,
            complexity=self._get_complexity(transition.to_state),
        )

    def _get_complexity(self, state_name: str) -> TurnComplexity:
        """Determine complexity for V2V routing"""
        if state_name in self.simple_states:
            return TurnComplexity.SIMPLE
        if state_name in self.complex_states:
            return TurnComplexity.COMPLEX

        # Check state definition
        state = self.states.get(state_name)
        if state:
            return state.complexity

        return TurnComplexity.COMPLEX  # Default to complex for safety

    def _fallback_result(self, context: ConversationContext) -> TransitionResult:
        """Return a safe fallback result"""
        return TransitionResult(
            new_state=context.current_state,
            response_keys=["safe_fallback"],
            complexity=TurnComplexity.COMPLEX,
        )

    def handle_timeout(self, context: ConversationContext) -> TransitionResult:
        """Handle a timeout in the current state"""
        current_state = self.states.get(context.current_state)
        if not current_state:
            return self._fallback_result(context)

        # Find timeout transition
        for transition in current_state.transitions:
            if transition.type == TransitionType.TIMEOUT:
                return self._execute_transition(context, transition)

        # No timeout transition - use fallback
        return self._fallback_result(context)

    def handle_transfer_result(
        self,
        context: ConversationContext,
        success: bool,
    ) -> TransitionResult:
        """Handle the result of a call transfer attempt"""
        current_state = self.states.get(context.current_state)
        if not current_state:
            return self._fallback_result(context)

        # Find appropriate transition
        target_type = TransitionType.TRANSFER_SUCCESS if success else TransitionType.TRANSFER_FAILED

        for transition in current_state.transitions:
            if transition.type == target_type:
                return self._execute_transition(context, transition)

        return self._fallback_result(context)

    def get_state(self, state_name: str) -> Optional[State]:
        """Get a state by name"""
        return self.states.get(state_name)

    def is_terminal(self, state_name: str) -> bool:
        """Check if a state is terminal"""
        state = self.states.get(state_name)
        return state.is_terminal if state else False


def load_flow_config(flow_name: str, config_dir: Optional[Path] = None) -> dict:
    """
    Load a flow configuration from YAML file.

    Args:
        flow_name: Name of the flow (e.g., 'motor_renewal')
        config_dir: Optional config directory path

    Returns:
        Parsed flow configuration dict
    """
    if config_dir is None:
        config_dir = Path(__file__).parent.parent.parent / "config" / "flows"

    flow_path = config_dir / f"{flow_name}.yaml"

    if not flow_path.exists():
        raise FileNotFoundError(f"Flow configuration not found: {flow_path}")

    with open(flow_path) as f:
        return yaml.safe_load(f)


def create_state_machine(flow_name: str = "motor_renewal") -> StateMachine:
    """
    Create a state machine from a flow configuration.

    Args:
        flow_name: Name of the flow to load

    Returns:
        Configured StateMachine instance
    """
    config = load_flow_config(flow_name)
    return StateMachine(config)
