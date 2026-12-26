"""Signed grant model, canonical encoding and verification.

Wire format (shared with the PHP SDK and the SLE backend, see
``sdks/WIRE_FORMAT.md``)::

    {
      "algorithm": "Ed25519",
      "key_id": "sle-2026-01",
      "payload": { ...grant fields... },
      "signature": "<base64 Ed25519 signature>"
    }

The signature covers the canonical JSON of ``payload``: keys sorted, no
insignificant whitespace, ASCII-escaped (exactly the backend's
``json.dumps(payload, sort_keys=True, separators=(",", ":"))``).
"""

import base64
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import _ed25519
from .errors import (
    BINDING_MISMATCH,
    FEATURE_NOT_INCLUDED,
    GRACE_PERIOD,
    INVALID_SIGNATURE,
    LICENSE_EXPIRED,
    LICENSE_REVOKED,
    LICENSE_SUSPENDED,
    NO_GRANT,
    OFFLINE_WINDOW_EXPIRED,
    OK,
    TRIAL,
    UNKNOWN_FEATURE,
    UNKNOWN_KEY,
    GrantVerificationError,
)

SIGNING_PREFIX = b""  # backend signs canonical JSON directly
CLOCK_SKEW_SECONDS = 300


def _canonical(value):
    if isinstance(value, dict):
        return {k: _canonical(value[k]) for k in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    return value


def canonical_json(value) -> bytes:
    return json.dumps(
        _canonical(value), ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")


def signing_bytes(payload: dict) -> bytes:
    return SIGNING_PREFIX + canonical_json(payload)


def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str):
        raise ValueError("expected base64url string")
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_")


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def parse_public_key(key) -> bytes:
    """Accept raw 32 bytes, base64/base64url/hex of the raw key, or PEM SPKI."""
    if isinstance(key, (bytes, bytearray)):
        raw = bytes(key)
        if len(raw) == 32:
            return raw
        key = raw.decode("utf-8")
    if not isinstance(key, str):
        raise ValueError("unsupported public key type")
    text = key.strip()
    if "BEGIN PUBLIC KEY" in text:
        body = "".join(
            line.strip() for line in text.splitlines() if "---" not in line
        )
        der = base64.b64decode(body)
        if len(der) < 32:
            raise ValueError("PEM public key too short")
        return der[-32:]  # Ed25519 SPKI ends with the raw 32-byte key
    if len(text) == 64:
        try:
            return bytes.fromhex(text)
        except ValueError:
            pass
    raw = b64url_decode(text)
    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return raw


def parse_time(value):
    """Parse an ISO-8601 timestamp (``Z`` or offset) to an aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class FeatureDecision:
    allowed: bool
    reason: str
    feature: str = ""

    def __bool__(self):
        return self.allowed


@dataclass(frozen=True)
class Limit:
    """Result of ``get_limit``. ``allowance=None`` + policy
    ``unlimited`` is the explicit unlimited value; ``0`` means no usage.
    ``reason`` distinguishes a usable grace/trial allowance from an
    expired/offline one (allowance forced to ``0`` when not usable)."""

    feature: str
    unit: str = ""
    policy: str = "hard"  # hard | billable_excess | unlimited
    allowance: object = 0  # number, or None when unlimited
    revision: int = 0
    known: bool = True
    reason: str = OK

    @property
    def unlimited(self) -> bool:
        # Allowance is None only for a currently usable unlimited limit;
        # an expired/offline unlimited limit reports allowance 0.
        return self.allowance is None


@dataclass(frozen=True)
class UpdateDecision:
    allowed: bool
    reason: str
    version: str = ""
    channel: str = "stable"

    def __bool__(self):
        return self.allowed


@dataclass(frozen=True)
class Grant:
    payload: dict
    key_id: str = ""
    signed: dict = field(default_factory=dict, repr=False)

    @property
    def license_id(self):
        return self.payload.get("license_id")

    @property
    def product_code(self):
        return self.payload.get("product_code") or self.payload.get("product")

    @property
    def tenant_id(self):
        return self.payload.get("tenant_id")

    @property
    def deployment(self):
        return self.payload.get("deployment")

    @property
    def installation_id(self):
        return self.payload.get("installation_id")

    @property
    def revision(self) -> int:
        return int(self.payload.get("revision") or 0)

    @property
    def status(self) -> str:
        return str(self.payload.get("status") or self.payload.get("state") or "active")

    @property
    def features(self):
        """Enabled feature codes. Backend sends a ``{code: true}`` map; a list
        of codes is also accepted."""
        raw = self.payload.get("features") or {}
        if isinstance(raw, dict):
            return [code for code, enabled in raw.items() if enabled]
        return list(raw)

    @property
    def known_features(self):
        raw = self.payload.get("features") or {}
        return set(raw) if isinstance(raw, dict) else set(raw)

    @property
    def limits(self):
        return dict(self.payload.get("limits") or {})

    @property
    def issued_at(self):
        return parse_time(self.payload.get("issued_at"))

    @property
    def expires_at(self):
        return parse_time(self.payload.get("expires_at"))

    @property
    def grace_until(self):
        return parse_time(self.payload.get("grace_until"))

    @property
    def offline_until(self):
        return parse_time(self.payload.get("offline_until"))

    @property
    def updates_until(self):
        return parse_time(self.payload.get("updates_until"))

    def state_at(self, now: datetime) -> str:
        """Effective state: active|trial|grace_period|expired|suspended|revoked|
        offline_window_expired. A failed sync never extends validity.

        Dates win over the ``grace``/``expired`` label: a grant issued during
        grace (LIC-05) stays usable until ``grace_until`` even when its
        ``offline_until`` was clamped to the already-past ``expires_at``
        (offline deadline earlier than issue). In that case ``grace_until``
        is the controlling bound. An offline deadline that genuinely falls
        inside the grace window (after ``expires_at``) still requires a
        sync once it passes, as does one on an active/perpetual grant."""
        if self.status in ("suspended", "revoked"):
            return self.status
        expires, grace, offline = self.expires_at, self.grace_until, self.offline_until
        if expires is not None and now > expires:
            if grace is None or now > grace:
                return "expired"
            state = GRACE_PERIOD
            if offline is not None and offline > expires and now > offline:
                return OFFLINE_WINDOW_EXPIRED
            return state
        if self.status == "expired":
            return "expired"
        state = TRIAL if self.status == "trial" else "active"
        if offline is not None and now > offline:
            return OFFLINE_WINDOW_EXPIRED
        return state

    def usable_at(self, now: datetime) -> bool:
        return self.state_at(now) in ("active", TRIAL, GRACE_PERIOD)

    def has_feature(self, feature: str, now: datetime) -> FeatureDecision:
        state = self.state_at(now)
        if state == "suspended":
            return FeatureDecision(False, LICENSE_SUSPENDED, feature)
        if state == "revoked":
            return FeatureDecision(False, LICENSE_REVOKED, feature)
        if state == "expired":
            return FeatureDecision(False, LICENSE_EXPIRED, feature)
        if state == OFFLINE_WINDOW_EXPIRED:
            return FeatureDecision(False, OFFLINE_WINDOW_EXPIRED, feature)
        known = self.known_features | set(self.limits)
        if feature not in known:
            # Unknown keys deny new operations. A key present
            # only in limits is a meter, not a boolean feature.
            return FeatureDecision(False, UNKNOWN_FEATURE, feature)
        if feature not in self.features:
            return FeatureDecision(False, FEATURE_NOT_INCLUDED, feature)
        reason = state if state in (GRACE_PERIOD, TRIAL) else OK
        return FeatureDecision(True, reason, feature)

    def get_limit(self, feature: str, now: datetime = None) -> Limit:
        """Entitlement limit. With ``now`` (the client always passes its
        clock) an expired/offline/suspended/revoked grant reports allowance
        ``0`` with the denying ``reason``; a grace grant reports its real
        allowance with reason ``grace_period``."""
        entry = self.limits.get(feature)
        if not isinstance(entry, dict):
            return Limit(feature=feature, allowance=0, revision=self.revision, known=False)
        policy = str(entry.get("policy") or "hard")
        allowance = entry.get("allowance")
        if policy == "unlimited":
            allowance = None
        reason = OK
        if now is not None:
            state = self.state_at(now)
            if state in (GRACE_PERIOD, TRIAL):
                reason = state
            elif state != "active":
                reason = {
                    "expired": LICENSE_EXPIRED,
                    "suspended": LICENSE_SUSPENDED,
                    "revoked": LICENSE_REVOKED,
                }.get(state, state)
                allowance = 0
        return Limit(
            feature=feature,
            unit=str(entry.get("unit") or ""),
            policy=policy,
            allowance=allowance,
            revision=self.revision,
            known=True,
            reason=reason,
        )


_REQUIRED = ("license_id", "tenant_id", "deployment", "revision",
             "features", "limits", "issued_at", "offline_until")


def verify_grant(signed, public_keys, *, expected_product=None, expected_tenant=None,
                 expected_installation=None, expected_deployment=None, now=None) -> Grant:
    """Verify signature, structure and binding of a signed grant.

    ``public_keys`` is the versioned trusted key set: ``{key_id: key}`` where a
    key is raw bytes, base64/base64url/hex, or PEM. Keeping the previous key in
    the set is what makes rotation across an offline interval work (SDK-02).
    Raises :class:`GrantVerificationError` with a stable code on any failure.
    """
    if not isinstance(signed, dict):
        raise GrantVerificationError(INVALID_SIGNATURE, "malformed signed grant")
    payload = signed.get("payload") or signed.get("grant")
    if not isinstance(payload, dict):
        raise GrantVerificationError(INVALID_SIGNATURE, "malformed signed grant")
    key_id = signed.get("key_id") or payload.get("key_id") or ""
    if signed.get("algorithm", "Ed25519") != "Ed25519":
        raise GrantVerificationError(INVALID_SIGNATURE, "unsupported grant algorithm")
    if not public_keys or key_id not in public_keys:
        raise GrantVerificationError(UNKNOWN_KEY, f"untrusted grant key id: {key_id!r}")
    try:
        signature = b64url_decode(signed.get("signature") or "")
        public_key = parse_public_key(public_keys[key_id])
    except (ValueError, TypeError) as exc:
        raise GrantVerificationError(INVALID_SIGNATURE, f"malformed grant signature/key: {exc}")
    if not _ed25519.verify(public_key, signature, signing_bytes(payload)):
        raise GrantVerificationError(INVALID_SIGNATURE, "grant signature verification failed")

    for name in _REQUIRED:
        if payload.get(name) is None:
            raise GrantVerificationError(INVALID_SIGNATURE, f"grant missing field: {name}")
    if not (payload.get("product_code") or payload.get("product")):
        raise GrantVerificationError(INVALID_SIGNATURE, "grant missing field: product")
    if not isinstance(payload["features"], (list, dict)) or not isinstance(payload["limits"], dict):
        raise GrantVerificationError(INVALID_SIGNATURE, "grant features/limits have wrong type")
    if not isinstance(payload["revision"], int) or payload["revision"] < 1:
        raise GrantVerificationError(INVALID_SIGNATURE, "grant revision must be a positive integer")
    try:
        issued = parse_time(payload["issued_at"])
        parse_time(payload["offline_until"])
        for name in ("expires_at", "grace_until", "updates_until", "support_until"):
            parse_time(payload.get(name))
    except (ValueError, TypeError) as exc:
        raise GrantVerificationError(INVALID_SIGNATURE, f"grant has invalid timestamp: {exc}")
    now = now or datetime.now(timezone.utc)
    if issued.timestamp() > now.timestamp() + CLOCK_SKEW_SECONDS:
        raise GrantVerificationError(INVALID_SIGNATURE, "grant issued in the future")

    for label, expected, actual in (
        ("product", expected_product, payload.get("product_code") or payload.get("product")),
        ("tenant", expected_tenant, payload.get("tenant_id")),
        ("installation", expected_installation, payload.get("installation_id")),
        ("deployment", expected_deployment, payload.get("deployment")),
    ):
        if expected is not None and str(expected) != str(actual):
            raise GrantVerificationError(
                BINDING_MISMATCH, f"grant {label} binding mismatch")
    return Grant(payload=dict(payload), key_id=key_id, signed=dict(signed))
