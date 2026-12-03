"""Tenant-aware persistence boundaries.

The legacy :class:`ahub.persistence.DatabaseManager` remains available to the
local desktop compatibility path.  New application code should depend on the
repositories exported here instead: every user-resource operation requires a
tenant id and puts it in the SQL predicate.
"""

from .core import (
    AgentMailRepository,
    AgentRepository,
    ArticleRepository,
    FavoriteRepository,
    InMemoryUploadRepository,
    MiniProgramRepository,
    RepositoryError,
    RemoteAgentRepository,
    RoomRepository,
    SocialRepository,
    MessageRepository,
    SystemRepository,
    TenantConflictError,
    TenantRepositories,
    TenantRequiredError,
    TenantTerminalRepository,
    UploadMetadata,
    WalletRepository,
)

__all__ = [
    "AgentMailRepository",
    "AgentRepository",
    "ArticleRepository",
    "FavoriteRepository",
    "InMemoryUploadRepository",
    "MiniProgramRepository",
    "MessageRepository",
    "RepositoryError",
    "RemoteAgentRepository",
    "RoomRepository",
    "SocialRepository",
    "SystemRepository",
    "TenantConflictError",
    "TenantRepositories",
    "TenantRequiredError",
    "TenantTerminalRepository",
    "UploadMetadata",
    "WalletRepository",
]
