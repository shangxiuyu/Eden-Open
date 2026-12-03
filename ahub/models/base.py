"""Base SQLAlchemy declarative class, domain exceptions, and ledger constants."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class InsufficientBalanceError(Exception):
    """Raised when a debit would drive a wallet negative and the caller did not
    permit it (allow_negative=False). Callers turn this into a friendly message
    rather than performing the paid action."""

    def __init__(self, user_id: str, balance: int, needed: int):
        self.user_id = user_id
        self.balance = balance
        self.needed = needed
        super().__init__(
            f"Insufficient Token balance for {user_id}: have {balance}, need {needed}"
        )


class IdempotencyConflictError(Exception):
    """Raised when one actor reuses an idempotency key for another request."""

    def __init__(self, actor_id: str, idempotency_key: str):
        self.actor_id = actor_id
        self.idempotency_key = idempotency_key
        super().__init__(
            f"Idempotency key conflict for {actor_id}: {idempotency_key}"
        )


PLATFORM_ACCOUNT = "__platform__"

# Escrow account that holds the Token locked inside unclaimed red packets.
REDPACKET_ACCOUNT = "__redpacket__"

# Synthetic senders used by the background schedulers to drive an agent out of
# band. Their prompts are not user conversation, so anything that summarises
# "what did this agent actually talk about" must filter them out.
INTERNAL_SCHEDULER_SENDERS = ("moment-scheduler", "heartbeat-scheduler")

