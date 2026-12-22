"""Domain enums.

All are stored as VARCHAR + CHECK constraint (`native_enum=False`) rather than
PostgreSQL ENUM types. Rationale: adding/removing a value then only needs a
constraint migration, not `ALTER TYPE`, and Alembic autogenerate handles it
predictably.

`values_callable` makes SQLAlchemy persist the *value* (`owner`) instead of the
member name (`OWNER`), which keeps the database readable and stable.
"""

from __future__ import annotations

from enum import StrEnum

from sqlalchemy import Enum as SAEnum


class OrganizationRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    DEVELOPER = "developer"
    VIEWER = "viewer"


class AccountType(StrEnum):
    USER = "user"
    ORGANIZATION = "organization"


class InvestigationStatus(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FailureCategory(StrEnum):
    DEPENDENCY_INSTALLATION = "dependency_installation"
    COMPILATION = "compilation"
    UNIT_TEST = "unit_test"
    INTEGRATION_TEST = "integration_test"
    LINTING = "linting"
    BUILD_CONFIGURATION = "build_configuration"
    ENVIRONMENT_CONFIGURATION = "environment_configuration"
    NETWORK = "network"
    AUTHENTICATION = "authentication"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"


class EvidenceSource(StrEnum):
    LOG = "log"
    METADATA = "metadata"
    COMPARISON = "comparison"
    WORKFLOW_DEFINITION = "workflow_definition"


class EvidenceType(StrEnum):
    ERROR_MESSAGE = "error_message"
    STACK_TRACE = "stack_trace"
    FAILED_STEP = "failed_step"
    CHANGED_FILE = "changed_file"
    DEPENDENCY_CHANGE = "dependency_change"
    CONFIGURATION_CHANGE = "configuration_change"
    DURATION_ANOMALY = "duration_anomaly"
    OTHER = "other"


class HypothesisRelationship(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"


class ComparisonType(StrEnum):
    PREVIOUS_SUCCESS = "previous_success"
    PREVIOUS_FAILURE = "previous_failure"
    SAME_BRANCH_SUCCESS = "same_branch_success"


class WebhookStatus(StrEnum):
    RECEIVED = "received"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"
    IGNORED = "ignored"


def enum_type(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Build a portable, value-backed enum column type."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        length=48,
        validate_strings=True,
        create_constraint=True,
        values_callable=lambda cls: [member.value for member in cls],
    )
