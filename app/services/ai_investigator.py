"""Tier-2 AI financial-crime investigator backed by the Anthropic Claude API.

Invoked only when the deterministic rule score crosses ``AI_TRIGGER_SCORE``, so
low-risk traffic stays on the sub-15ms rules-only path. Uses the SDK's
structured-output helper (``messages.parse``) so the model's reply is validated
against :class:`AiVerdict` before it reaches the rest of the system.

If no API key is configured, or the API call fails for any reason, a
deterministic rule-derived verdict is returned instead - the pipeline never
breaks because the AI layer is unavailable.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import anthropic

from app.config import Settings, get_settings
from app.domain.constants import AI_CONTEXT_HISTORY_LIMIT
from app.domain.enums import FraudTypology, RuleCode
from app.repositories.base import UserHistory
from app.schemas.transaction import AiVerdict, TransactionRequest
from app.services.rules_engine import RuleEvaluation

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are a Tier-2 Financial Crime Investigator at an Indian payments company. "
    "You review transactions that a real-time rules engine has already flagged. "
    "Weigh the triggered rules against the user's recent behaviour, decide whether "
    "the pattern is genuine fraud or a legitimate outlier, and assign a typology. "
    "Prefer 'Legitimate Outlier' when the history plausibly explains the activity. "
    "Keep analyst_summary to exactly two sentences: why it was flagged, and the "
    "recommended next action."
)

# Typologies the investigator is asked to choose from.
_TYPOLOGY_OPTIONS = (
    FraudTypology.ACCOUNT_TAKEOVER,
    FraudTypology.CARD_TESTING,
    FraudTypology.MULE_TRANSFER,
    FraudTypology.LEGITIMATE_OUTLIER,
)

# Deterministic typology mapping used by mock mode and as the failure fallback.
_MOCK_TYPOLOGY: dict[RuleCode, FraudTypology] = {
    RuleCode.VELOCITY_ATTACK: FraudTypology.CARD_TESTING,
    RuleCode.NEW_DEVICE: FraudTypology.ACCOUNT_TAKEOVER,
    RuleCode.IMPOSSIBLE_TRAVEL: FraudTypology.ACCOUNT_TAKEOVER,
    RuleCode.HIGH_AMOUNT_ANOMALY: FraudTypology.MULE_TRANSFER,
}


@dataclass(frozen=True, slots=True)
class InvestigationResult:
    """AI verdict plus the mode that produced it."""

    verdict: AiVerdict
    mode: str  # "claude" | "mock" | "fallback"


def _format_history(history: UserHistory) -> str:
    """Render the user's recent transactions as a compact table for the prompt."""
    points = history.recent[:AI_CONTEXT_HISTORY_LIMIT]
    if not points:
        return "No prior transactions on record (new user)."

    lines = [
        f"- {point.timestamp.isoformat()} | {point.amount:.2f} | "
        f"{point.merchant or 'unknown'} | {point.location} | device={point.device_id}"
        for point in points
    ]
    return "\n".join(lines)


def _build_prompt(
    txn: TransactionRequest, evaluation: RuleEvaluation, history: UserHistory
) -> str:
    """Assemble the investigation brief sent to Claude."""
    rules = "\n".join(
        f"- {detail.code} (+{detail.points}): {detail.description}"
        for detail in evaluation.details
    ) or "- none"

    typologies = ", ".join(f'"{option}"' for option in _TYPOLOGY_OPTIONS)

    return (
        "## Transaction under review\n"
        f"id: {txn.transaction_id}\n"
        f"user: {txn.user_id}\n"
        f"amount: {txn.amount:.2f} {txn.currency}\n"
        f"merchant: {txn.merchant} (category: {txn.category})\n"
        f"location: {txn.location}\n"
        f"device: {txn.device_id}\n"
        f"timestamp: {txn.timestamp.isoformat()}\n\n"
        "## Rules engine output\n"
        f"rule_score: {evaluation.score}/100\n"
        f"triggered rules:\n{rules}\n\n"
        "## User behavioural baseline\n"
        f"lifetime transactions: {history.transaction_count}\n"
        f"average amount: {history.average_amount:.2f}\n"
        f"known devices: {len(history.known_devices)}\n"
        f"home location: {history.profile.home_location if history.profile else 'unknown'}\n\n"
        f"## Last {AI_CONTEXT_HISTORY_LIMIT} transactions\n"
        f"{_format_history(history)}\n\n"
        "## Your task\n"
        f"Choose fraud_typology from exactly one of: {typologies}.\n"
        "Set adjusted_risk_score (0-100) based on your own judgement of the evidence; "
        "lower it when the history explains the behaviour and raise it when the rules "
        "corroborate each other."
    )


def _deterministic_verdict(
    evaluation: RuleEvaluation, baseline_score: int, reason: str
) -> AiVerdict:
    """Build a rule-derived verdict for mock mode and API failures."""
    typology = FraudTypology.LEGITIMATE_OUTLIER
    for code in evaluation.triggered:
        if code in _MOCK_TYPOLOGY:
            typology = _MOCK_TYPOLOGY[code]
            break

    # Deliberately does NOT re-list the triggered rules: the alert body already
    # shows them, and repeating them made the message read as duplicated noise.
    action = (
        "Hold the payment and contact the customer on a known-good number before releasing it."
        if baseline_score >= 75
        else "Review the customer's recent activity and confirm the payment with them."
    )
    summary = f"Consistent with {typology}. Recommended action: {action}"
    logger.debug("Deterministic verdict used (%s)", reason)
    return AiVerdict(
        adjusted_risk_score=baseline_score,
        fraud_typology=str(typology),
        analyst_summary=summary,
    )


class AiInvestigator:
    """Wraps the Anthropic client with validation, timeouts and safe fallbacks."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client: anthropic.Anthropic | None = None

        if self._settings.ai_enabled:
            self._client = anthropic.Anthropic(
                api_key=self._settings.anthropic_api_key,
                timeout=self._settings.ai_timeout_seconds,
                max_retries=1,
            )
            logger.info("AI investigator live on model %s", self._settings.anthropic_model)
        else:
            logger.warning("ANTHROPIC_API_KEY not set - AI investigator running in mock mode")

    @property
    def mode(self) -> str:
        """Either ``live`` or ``mock``, for the health endpoint."""
        return "live" if self._client else "mock"

    def investigate(
        self,
        txn: TransactionRequest,
        evaluation: RuleEvaluation,
        history: UserHistory,
        baseline_score: int,
    ) -> InvestigationResult:
        """Return a structured verdict, never raising to the caller."""
        if self._client is None:
            return InvestigationResult(
                verdict=_deterministic_verdict(evaluation, baseline_score, "mock mode"),
                mode="mock",
            )

        try:
            response = self._client.messages.parse(
                model=self._settings.anthropic_model,
                max_tokens=self._settings.ai_max_tokens,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": _build_prompt(txn, evaluation, history)}],
                output_format=AiVerdict,
            )
        except anthropic.RateLimitError:
            logger.warning("Anthropic rate limit hit for %s", txn.transaction_id)
            return self._fallback(evaluation, baseline_score, "AI rate limited")
        except anthropic.APIStatusError as error:
            logger.warning(
                "Anthropic API error %s for %s", error.status_code, txn.transaction_id
            )
            return self._fallback(evaluation, baseline_score, "AI service error")
        except anthropic.APIConnectionError:
            logger.warning("Anthropic connection failed for %s", txn.transaction_id)
            return self._fallback(evaluation, baseline_score, "AI unreachable")

        verdict = response.parsed_output
        if verdict is None:
            logger.warning("Anthropic returned unparsable output for %s", txn.transaction_id)
            return self._fallback(evaluation, baseline_score, "AI response invalid")

        return InvestigationResult(verdict=verdict, mode="claude")

    @staticmethod
    def _fallback(
        evaluation: RuleEvaluation, baseline_score: int, reason: str
    ) -> InvestigationResult:
        return InvestigationResult(
            verdict=_deterministic_verdict(evaluation, baseline_score, reason),
            mode="fallback",
        )


_investigator: AiInvestigator | None = None


def get_investigator() -> AiInvestigator:
    """Return the process-wide investigator, constructing it on first use."""
    global _investigator
    if _investigator is None:
        _investigator = AiInvestigator()
    return _investigator


def reset_investigator_cache() -> None:
    """Clear the cached investigator. Used by tests that change the API key."""
    global _investigator
    _investigator = None
