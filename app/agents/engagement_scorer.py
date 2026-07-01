"""
Scores lead engagement and decides when to move to the awareness sequence.

Simple, transparent rule system. Easy to tune as you observe real data.
"""

from app.db.models import Lead, LeadStatus, ReplyIntent

# Point values per signal
SCORE_OPEN = 1
SCORE_CLICK = 3
SCORE_REPLY = 10

INTENT_BONUS = {
    ReplyIntent.INTERESTED: 15,
    ReplyIntent.QUESTION: 10,
    ReplyIntent.REFERRAL: 8,
    ReplyIntent.OBJECTION: 5,
    ReplyIntent.NOT_NOW: 3,
    ReplyIntent.OTHER: 1,
    ReplyIntent.OUT_OF_OFFICE: 0,
    ReplyIntent.UNSUBSCRIBE: -100,
}

# Threshold to auto-move to awareness sequence
AWARENESS_THRESHOLD = 10


def apply_event(lead: Lead, event_type: str, intent: ReplyIntent | None = None) -> int:
    """Update lead.engagement_score and lead.status. Returns the new score."""
    delta = 0
    if event_type == "open":
        delta = SCORE_OPEN
    elif event_type == "click":
        delta = SCORE_CLICK
    elif event_type == "reply":
        delta = SCORE_REPLY + (INTENT_BONUS.get(intent, 0) if intent else 0)

    lead.engagement_score = (lead.engagement_score or 0) + delta

    # Hard rule: unsubscribe → out
    if intent == ReplyIntent.UNSUBSCRIBE:
        lead.status = LeadStatus.UNSUBSCRIBED
        return lead.engagement_score

    # Promote to awareness if threshold met and not already in awareness
    if (
        lead.engagement_score >= AWARENESS_THRESHOLD
        and lead.status != LeadStatus.AWARENESS
        and lead.status != LeadStatus.UNSUBSCRIBED
    ):
        lead.status = LeadStatus.ENGAGED  # marker; the worker will then call Smartlead move

    return lead.engagement_score


def should_move_to_awareness(lead: Lead) -> bool:
    return lead.status == LeadStatus.ENGAGED
