"""Syftnex License Engine (SLE) Python SDK — SRS section 12 contract."""

from .client import (
    ActivationResult,
    DeactivationResult,
    LicenseContext,
    SleClient,
    SyncResult,
    UsageResult,
)
from .errors import GrantVerificationError, SleError
from .grant import (
    FeatureDecision,
    Grant,
    Limit,
    UpdateDecision,
    canonical_json,
    signing_bytes,
    verify_grant,
)

__version__ = "1.0.0"
__all__ = [
    "SleClient", "LicenseContext", "Grant", "verify_grant", "signing_bytes",
    "canonical_json", "FeatureDecision", "Limit", "UpdateDecision",
    "ActivationResult", "SyncResult", "UsageResult", "DeactivationResult",
    "SleError", "GrantVerificationError", "__version__",
]
