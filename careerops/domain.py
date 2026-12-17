"""Pure domain guards. Persistence and external submission are not implemented."""
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
import unicodedata


class State(StrEnum):
    DISCOVERED = "discovered"
    PREPARED = "prepared"
    NEEDS_ACTION = "needs_action"
    RESERVED = "reserved"
    UNCERTAIN = "uncertain"
    SENT = "sent"
    RECEIVED = "received"
    BOUNCED = "bounced"
    REJECTED = "rejected"


class Evidence(StrEnum):
    SEND_ACCEPTED = "send_accepted"
    PORTAL_CONFIRMED = "portal_confirmed"
    RECRUITER_ACK = "recruiter_ack"
    DELIVERY_FAILURE = "delivery_failure"
    RECRUITER_REJECTION = "recruiter_rejection"


_TRANSITIONS = {
    State.DISCOVERED: {State.PREPARED, State.NEEDS_ACTION},
    State.PREPARED: {State.RESERVED, State.NEEDS_ACTION},
    State.NEEDS_ACTION: {State.PREPARED},
    State.RESERVED: {State.SENT, State.UNCERTAIN, State.NEEDS_ACTION},
    State.UNCERTAIN: {State.SENT, State.RECEIVED, State.BOUNCED},
    State.SENT: {State.RECEIVED, State.BOUNCED, State.REJECTED},
    State.RECEIVED: {State.REJECTED},
    State.BOUNCED: set(),
    State.REJECTED: set(),
}
_REQUIRED = {
    State.SENT: {Evidence.SEND_ACCEPTED, Evidence.PORTAL_CONFIRMED},
    State.RECEIVED: {Evidence.RECRUITER_ACK},
    State.BOUNCED: {Evidence.DELIVERY_FAILURE},
    State.REJECTED: {Evidence.RECRUITER_REJECTION},
}


def transition(current: State, target: State, evidence: Evidence | None = None) -> State:
    """Reject unsupported transitions and unsubstantiated outcomes."""
    if target not in _TRANSITIONS[current]:
        raise ValueError("Invalid state transition")
    if target in _REQUIRED and evidence not in _REQUIRED[target]:
        raise ValueError("Outcome requires matching evidence")
    return target


def _normalise(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def offer_key(tenant_id: str, employer: str, title: str, reference: str = "") -> str:
    """Stable candidate-scoped key; reference preferred when available.

    Cross-source aliases and collisions require persistent reconciliation.
    """
    tenant_id = tenant_id.strip()
    employer, title, reference = map(_normalise, (employer, title, reference))
    if not tenant_id or not employer or not title:
        raise ValueError("Missing offer identity")
    parts = (tenant_id, employer, "ref" if reference else "title", reference or title)
    encoded = "".join(f"{len(part)}:{part}" for part in parts)
    return sha256(encoded.encode()).hexdigest()


@dataclass(frozen=True)
class SendPolicy:
    live_mode: bool = False
    consent: bool = False
    channel_allowed: bool = False
    emergency_stop: bool = False
    daily_limit: int = 10

    def permits(self, *, reserved_today: int, state: State) -> bool:
        """Local policy only; J02 must enforce atomic persistent reservations."""
        return (
            self.live_mode
            and self.consent
            and self.channel_allowed
            and not self.emergency_stop
            and 0 <= reserved_today < self.daily_limit
            and state == State.PREPARED
        )
