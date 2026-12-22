"""SQLAlchemy model registry.

Importing this package registers every table on ``Base.metadata``. Alembic's
``env.py`` imports it before autogenerate, so a new model is never silently
missing from a migration.

Order matters only for readability; SQLAlchemy resolves string-based
relationships through its registry.
"""

from app.models.audit import AuditLog
from app.models.enums import (
    AccountType,
    ComparisonType,
    EvidenceSource,
    EvidenceType,
    FailureCategory,
    HypothesisRelationship,
    InvestigationStatus,
    OrganizationRole,
    WebhookStatus,
)
from app.models.github import GithubInstallation, Repository
from app.models.investigation import (
    EvidenceItem,
    FailureClassification,
    HistoricalComparison,
    HypothesisEvidence,
    InvestigationJob,
    InvestigationReport,
    RootCauseHypothesis,
)
from app.models.organization import Organization, OrganizationMember
from app.models.session import OAuthState, UserSession
from app.models.user import User
from app.models.webhook import WebhookDelivery
from app.models.workflow import WorkflowJob, WorkflowLog, WorkflowRun, WorkflowStep

__all__ = [
    "AccountType",
    "AuditLog",
    "ComparisonType",
    "EvidenceItem",
    "EvidenceSource",
    "EvidenceType",
    "FailureCategory",
    "FailureClassification",
    "GithubInstallation",
    "HistoricalComparison",
    "HypothesisEvidence",
    "HypothesisRelationship",
    "InvestigationJob",
    "InvestigationReport",
    "InvestigationStatus",
    "OAuthState",
    "Organization",
    "OrganizationMember",
    "OrganizationRole",
    "Repository",
    "RootCauseHypothesis",
    "User",
    "UserSession",
    "WebhookDelivery",
    "WebhookStatus",
    "WorkflowJob",
    "WorkflowLog",
    "WorkflowRun",
    "WorkflowStep",
]
