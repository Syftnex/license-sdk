"""Stable error vocabulary shared by the Python and PHP SDKs (SRS SDK-01)."""

# Reason / error codes. These strings are part of the wire contract; do not rename.
OK = "ok"
GRACE_PERIOD = "grace_period"
TRIAL = "trial"
NO_GRANT = "no_grant"
UNKNOWN_FEATURE = "unknown_feature"
FEATURE_NOT_INCLUDED = "feature_not_included"
MISSING_ENTITLEMENT = "missing_entitlement"
INVALID_SIGNATURE = "invalid_signature"
UNKNOWN_KEY = "unknown_key"
BINDING_MISMATCH = "binding_mismatch"
OLDER_REVISION = "older_revision"
OFFLINE_WINDOW_EXPIRED = "offline_window_expired"
LICENSE_EXPIRED = "license_expired"
LICENSE_SUSPENDED = "suspended"
LICENSE_REVOKED = "revoked"
CAPACITY_EXHAUSTED = "capacity_exhausted"
SERVICE_UNAVAILABLE = "service_unavailable"
INVALID_REQUEST = "invalid_request"
UNAUTHORIZED = "unauthorized"
FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
CONFLICT = "conflict"
USAGE_CONFLICT = "usage_conflict"
RATE_LIMITED = "rate_limited"
MAINTENANCE_EXPIRED = "maintenance_expired"
CHANNEL_MISMATCH = "channel_mismatch"
VERSION_NOT_ELIGIBLE = "version_not_eligible"
PRODUCT_MISMATCH = "product_mismatch"
PENDING_RELEASE = "pending_release"

_RECOVERY = {
    SERVICE_UNAVAILABLE: "Check connectivity and retry sync; the last verified grant remains usable within its offline window.",
    INVALID_SIGNATURE: "Do not trust this grant. Re-sync from SLE; if it persists, contact Syftnex support.",
    UNKNOWN_KEY: "Update the SDK trusted public-key set, then re-sync.",
    OFFLINE_WINDOW_EXPIRED: "Reconnect to SLE and sync to refresh the grant.",
    LICENSE_EXPIRED: "Renew the license in the Syftnex portal, then sync.",
    LICENSE_SUSPENDED: "Contact Syftnex support; access is suspended.",
    LICENSE_REVOKED: "Contact Syftnex support; this license was revoked.",
    MISSING_ENTITLEMENT: "This plan does not include the requested feature; upgrade in the Syftnex portal.",
    CAPACITY_EXHAUSTED: "Release an existing installation or buy additional installation capacity.",
    USAGE_CONFLICT: "A different value was already recorded for this source ID; reconcile before resubmitting under a new source ID.",
    MAINTENANCE_EXPIRED: "Renew maintenance/update coverage to install newer releases; the installed version keeps running.",
    PENDING_RELEASE: "Deactivation is queued and will complete on the next successful sync.",
}


class SleError(Exception):
    """An SDK failure with a stable machine-readable ``code`` (SRS SDK-01/API-02)."""

    def __init__(self, code, message="", *, status=None, request_id=None, retryable=False):
        self.code = code
        self.message = message or code
        self.status = status
        self.request_id = request_id
        self.retryable = retryable
        super().__init__(f"{code}: {self.message}")

    @property
    def recovery(self):
        """Safe recovery action to show an operator (SRS SDK-01)."""
        return _RECOVERY.get(self.code, "Contact Syftnex support with the request ID if shown.")


class GrantVerificationError(SleError):
    """Signature, binding or structural validation of a signed grant failed."""
