"""Syftnex License Engine client.

Operations: ``activate``, ``for_tenant``, ``has_feature``, ``get_limit``,
``sync``, ``report_usage``, ``can_update``, ``deactivate``.

Only product backends may use this client: never expose the
installation/product credential or a raw tenant ID from a browser to it.
``for_tenant`` therefore takes tenant context the server has already verified.
"""

import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from .errors import (
    CAPACITY_EXHAUSTED,
    CHANNEL_MISMATCH,
    CONFLICT,
    FORBIDDEN,
    INVALID_REQUEST,
    LICENSE_REVOKED,
    LICENSE_SUSPENDED,
    MAINTENANCE_EXPIRED,
    NO_GRANT,
    NOT_FOUND,
    OK,
    OLDER_REVISION,
    PENDING_RELEASE,
    PRODUCT_MISMATCH,
    RATE_LIMITED,
    SERVICE_UNAVAILABLE,
    UNAUTHORIZED,
    USAGE_CONFLICT,
    VERSION_NOT_ELIGIBLE,
    SleError,
)
from .grant import (
    FeatureDecision,
    Grant,
    Limit,
    UpdateDecision,
    format_time,
    parse_time,
    verify_grant,
)

_STATUS_CODES = {
    400: INVALID_REQUEST, 401: UNAUTHORIZED, 403: FORBIDDEN, 404: NOT_FOUND,
    409: CONFLICT, 422: INVALID_REQUEST, 429: RATE_LIMITED,
}
_CHANNEL_RANK = {"stable": 0, "beta": 1, "alpha": 2}
_UNSET = object()


@dataclass(frozen=True)
class ActivationResult:
    installation_id: str
    installation_credential: str
    grant: Grant


@dataclass(frozen=True)
class SyncResult:
    grant: object  # Grant or None
    changed: bool
    stale: bool = False  # served from the last verified grant after a failure
    reason: str = OK


@dataclass(frozen=True)
class UsageResult:
    source_id: str
    accepted: bool
    duplicate: bool = False


@dataclass(frozen=True)
class DeactivationResult:
    released: bool
    pending: bool = False
    reason: str = OK


def _urllib_transport(method, url, headers, body, timeout):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, dict(response.headers), _loads(raw)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), _loads(exc.read())
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SleError(SERVICE_UNAVAILABLE, f"SLE unreachable: {exc}", retryable=True)


def _loads(raw):
    if not raw:
        return {}
    try:
        value = json.loads(raw.decode("utf-8"))
        return value if isinstance(value, dict) else {"data": value}
    except (ValueError, UnicodeDecodeError):
        return {}


def _version_key(version):
    parts = []
    for piece in str(version).lstrip("v").split("-")[0].split("."):
        parts.append(int(piece) if piece.isdigit() else 0)
    return tuple(parts + [0] * (3 - len(parts)))


class SleClient:
    """Client for one product installation (self-hosted) or product service (cloud).

    ``public_keys``: versioned trusted Ed25519 key set ``{key_id: key}``.
    ``credential``: installation credential (after activate) or, for cloud,
    the product service credential. ``cache_path``: optional JSON state file
    (grant + credential) written atomically with 0600 permissions; restrict it
    to the product service identity.
    ``transport``: injectable ``(method, url, headers, body, timeout) ->
    (status, headers, json_dict)`` for tests / custom HTTP stacks.
    """

    def __init__(self, base_url, product_code, public_keys, *, credential=None,
                 installation_id=None, instance_uuid=None, deployment=None, cache_path=None,
                 transport=None, timeout=10.0, max_retries=3, clock=None,
                 sleep=time.sleep, jitter=random.uniform):
        self.base_url = str(base_url).rstrip("/")
        self.product_code = product_code
        self.public_keys = dict(public_keys or {})
        self.credential = credential
        self.installation_id = installation_id  # server-issued, from activate
        self.instance_uuid = instance_uuid or installation_id  # client-generated binding
        self.deployment = deployment
        self.cache_path = cache_path
        self.transport = transport or _urllib_transport
        self.timeout = timeout
        self.max_retries = max(1, int(max_retries))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._sleep = sleep
        self._jitter = jitter
        self._grant = None
        self._tenant_id = None
        self._pending_deactivate = False
        if cache_path:
            self._load_state()

    # -- state -------------------------------------------------------------
    def _load_state(self):
        try:
            with open(self.cache_path, "r", encoding="utf-8") as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            return
        self.credential = self.credential or state.get("credential")
        self.installation_id = self.installation_id or state.get("installation_id")
        self.instance_uuid = self.instance_uuid or state.get("instance_uuid")
        self._tenant_id = state.get("tenant_id")
        self._pending_deactivate = bool(state.get("pending_deactivate"))
        signed = state.get("signed_grant")
        if signed:
            try:
                self._grant = self._verify(signed)
            except SleError:
                self._grant = None  # never trust an unverifiable cached grant

    def _save_state(self):
        if not self.cache_path:
            return
        state = {
            "credential": self.credential,
            "installation_id": self.installation_id,
            "instance_uuid": self.instance_uuid,
            "tenant_id": self._tenant_id,
            "pending_deactivate": self._pending_deactivate,
            "signed_grant": self._grant.signed if self._grant else None,
        }
        directory = os.path.dirname(os.path.abspath(self.cache_path))
        os.makedirs(directory, exist_ok=True)
        tmp = f"{self.cache_path}.tmp-{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(tmp, self.cache_path)

    def _verify(self, signed, expected_tenant=_UNSET):
        return verify_grant(
            signed, self.public_keys,
            expected_product=self.product_code,
            expected_tenant=self._tenant_id if expected_tenant is _UNSET else expected_tenant,
            expected_installation=self.installation_id,
            expected_deployment=self.deployment,
            now=self._clock(),
        )

    @property
    def grant(self):
        return self._grant

    def now(self):
        return self._clock()

    # -- HTTP --------------------------------------------------------------
    def _request(self, method, path, body=None, *, idempotency_key=None,
                 credential=None, retry=True):
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "syftnex-sle-python/1.0"}
        token = credential if credential is not None else self.credential
        if token:
            headers["Authorization"] = f"Bearer {token}"
            headers["X-Installation-Credential"] = token
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        attempts = self.max_retries if retry else 1
        last_error = None
        for attempt in range(attempts):
            try:
                status, _resp_headers, payload = self.transport(
                    method, self.base_url + path, headers, body, self.timeout)
            except SleError as exc:  # transport-level failure (unavailable)
                last_error = exc
                status, payload = None, {}
            if status is not None and 200 <= status < 300:
                return payload
            error = last_error if status is None else self._error_from(status, payload)
            last_error = error
            # Never retry permanent failures in a tight loop (SDK-01): only
            # unavailable / throttled / server errors, with backoff + jitter.
            if not error.retryable or attempt == attempts - 1:
                raise error
            self._sleep(min(30.0, (2 ** attempt) * 0.5) + self._jitter(0, 0.25))
        raise last_error

    @staticmethod
    def _error_from(status, payload):
        detail = payload.get("error") if isinstance(payload.get("error"), dict) else payload
        code = detail.get("code") or _STATUS_CODES.get(status) or SERVICE_UNAVAILABLE
        if status >= 500:
            code = detail.get("code") or SERVICE_UNAVAILABLE
        message = detail.get("message") or detail.get("detail") or f"SLE returned HTTP {status}"
        if not isinstance(message, str):
            message = f"SLE returned HTTP {status}"
        return SleError(code, message, status=status,
                        request_id=detail.get("request_id") or payload.get("request_id"),
                        retryable=status == 429 or status >= 500)

    @staticmethod
    def _signed_grant_from(payload):
        if isinstance(payload.get("payload"), dict) and payload.get("signature"):
            return payload  # response body is the signed grant itself
        for key in ("signed_grant", "grant"):
            value = payload.get(key)
            if isinstance(value, dict) and isinstance(
                    value.get("payload") or value.get("grant"), dict):
                return value
        return None

    def refresh_public_keys(self):
        """Merge SLE's published Ed25519 keys (GET /v1/signing-keys) into the
        trusted set for rotation. Prefer pinning keys in product config;
        fetching trusts TLS to the SLE host."""
        payload = self._request("GET", "/v1/signing-keys", None, credential="")
        for entry in payload.get("keys") or []:
            if entry.get("algorithm", "Ed25519") == "Ed25519" and entry.get("public_key"):
                self.public_keys[entry["key_id"]] = entry["public_key"]
        return dict(self.public_keys)

    def _accept_grant(self, signed, tenant_id=None):
        """Verify before replacing the local copy; reject older revisions."""
        grant = self._verify(signed, expected_tenant=tenant_id)
        if self._grant is not None and grant.revision < self._grant.revision:
            raise SleError(OLDER_REVISION,
                           f"grant revision {grant.revision} is older than "
                           f"current {self._grant.revision}; keeping current grant")
        changed = self._grant is None or grant.revision != self._grant.revision \
            or grant.signed != self._grant.signed
        self._grant = grant
        if tenant_id is not None:
            self._tenant_id = tenant_id
        elif grant.tenant_id is not None:
            self._tenant_id = grant.tenant_id
        self._save_state()
        return grant, changed

    # -- section 12 operations ---------------------------------------------
    def activate(self, activation_key, *, installation_id=None, instance_uuid=None,
                 app_version="", host=None) -> ActivationResult:
        """Exchange a one-time activation secret for a credential + signed grant.

        ``instance_uuid`` is the client-generated binding identifier (persist
        it; ``installation_id`` is accepted as its alias). Retrying the same
        secret + instance binding consumes no additional seat and returns the
        same grant; SLE does not re-issue the credential on a retry, so the
        stored credential is kept (LIC-02)."""
        instance_uuid = instance_uuid or installation_id or self.instance_uuid \
            or str(uuid.uuid4())
        self.instance_uuid = instance_uuid
        idempotency = hashlib.sha256(
            f"sle-activate:{activation_key}:{instance_uuid}:{self.product_code}"
            .encode("utf-8")).hexdigest()
        body = {"activation_secret": activation_key, "product_code": self.product_code,
                "instance_uuid": instance_uuid, "app_version": app_version,
                "host": host}
        payload = self._request("POST", "/v1/licenses/activate", body,
                                idempotency_key=idempotency, credential="")
        signed = self._signed_grant_from(payload)
        credential = (payload.get("installation_credential") or payload.get("credential")
                      or payload.get("token") or self.credential)
        if signed is None:
            raise SleError(SERVICE_UNAVAILABLE, "activation response missing signed grant")
        if not credential:
            raise SleError(UNAUTHORIZED,
                           "activation was a retry and SLE did not re-issue the "
                           "installation credential; release the installation in "
                           "the portal and activate with a new secret")
        self.installation_id = payload.get("installation_id") or self.installation_id
        grant, _ = self._accept_grant(signed)
        self.credential = credential
        self._pending_deactivate = False
        self._save_state()
        return ActivationResult(self.installation_id, credential, grant)

    def for_tenant(self, tenant_id, *, credential=None) -> "LicenseContext":
        """Load the cloud grant for a server-verified tenant (never a raw
        workspace ID taken from the browser). Returns a scoped context whose
        checks are bound to that tenant.

        Wire contract: ``POST /v1/licenses/sync`` with
        ``{product_code, tenant_id, installation_id: null, current_revision}``
        and the product service credential (``credential`` here, else the
        client's) as ``Authorization: Bearer``. Success is ``{grant: <signed
        tenant-scoped grant>}`` (``installation_id: null``) or
        ``{unchanged: true}`` on a later sync; denial is an error body
        ``{code, message, request_id}`` (401/403/404) raised as SleError.
        The returned grant's tenant/product binding is verified locally."""
        if not tenant_id:
            raise SleError(INVALID_REQUEST, "tenant_id is required")
        context = LicenseContext(self, str(tenant_id), credential=credential)
        context.sync()
        return context

    def has_feature(self, feature) -> FeatureDecision:
        if self._grant is None:
            return FeatureDecision(False, NO_GRANT, feature)
        return self._grant.has_feature(feature, self._clock())

    def get_limit(self, feature) -> Limit:
        if self._grant is None:
            return Limit(feature=feature, allowance=0, known=False,
                         reason=NO_GRANT)
        return self._grant.get_limit(feature, self._clock())

    def sync(self, *, tenant_id=None, credential=None) -> SyncResult:
        """Refresh the grant. On a transient failure the last verified grant is
        retained only within its allowed validity (SDK-01, section 11)."""
        # Installation sync is credential-only on SLE; a tenant_id selects the
        # cloud product-service form (see WIRE_FORMAT.md).
        body = None if tenant_id is None else {
            "product_code": self.product_code, "tenant_id": tenant_id,
            "installation_id": None,
            "current_revision": self._grant.revision if self._grant else None}
        try:
            payload = self._request("POST", "/v1/licenses/sync", body,
                                    credential=credential)
        except SleError as exc:
            # Stale fallback only while the grant is actually usable
            # (active/trial/grace). Expired or offline-expired grants are
            # not revived by a failed sync; has_feature/get_limit carry
            # the distinguishing reason.
            if exc.code in (SERVICE_UNAVAILABLE, RATE_LIMITED) and self._grant is not None \
                    and self._grant.usable_at(self._clock()):
                return SyncResult(self._grant, changed=False, stale=True, reason=exc.code)
            raise
        signed = self._signed_grant_from(payload)
        if signed is None:
            if payload.get("unchanged"):
                return SyncResult(self._grant, changed=False)
            status = payload.get("status")
            if status in ("suspended", "revoked"):
                raise SleError(LICENSE_SUSPENDED if status == "suspended" else LICENSE_REVOKED,
                               f"license is {status}")
            raise SleError(SERVICE_UNAVAILABLE, "sync response missing signed grant")
        grant, changed = self._accept_grant(signed, tenant_id=tenant_id if tenant_id is not None else self._tenant_id)
        return SyncResult(grant, changed=changed)

    def report_usage(self, meter_code, quantity, *, source_id, unit=None,
                     interval_start=None, interval_end=None, measured_at=None,
                     tenant_id=None, credential=None, license_id=None) -> UsageResult:
        """Send one approved aggregate measurement. Retrying the identical
        report (same ``source_id``) is safe; a conflicting value under the
        same ID is flagged by SLE as ``usage_conflict`` (USE-02). ``unit`` is
        accepted for caller-side checking; SLE validates the meter's unit."""
        if quantity is None or float(quantity) < 0:
            raise SleError(INVALID_REQUEST, "usage quantity must not be negative")
        if not source_id:
            raise SleError(INVALID_REQUEST, "source_id is required for usage deduplication")
        license_id = license_id or (self._grant.license_id if self._grant else None)
        if not license_id:
            raise SleError(INVALID_REQUEST,
                           "license_id is required (activate or sync first)")
        end = parse_time(interval_end) if interval_end else \
            (parse_time(measured_at) if measured_at else self._clock())
        start = parse_time(interval_start) if interval_start else end
        body = {
            "license_id": license_id,
            "meter_code": meter_code,
            "source_ref": str(source_id),
            "quantity": float(quantity),
            "interval_start": format_time(start),
            "interval_end": format_time(end),
        }
        idempotency = hashlib.sha256(
            f"sle-usage:{self.product_code}:{meter_code}:{source_id}".encode()).hexdigest()
        try:
            payload = self._request("POST", "/v1/usage", body,
                                    idempotency_key=idempotency, credential=credential)
        except SleError as exc:
            if exc.status == 409:
                raise SleError(USAGE_CONFLICT, exc.message, status=409,
                               request_id=exc.request_id)
            raise
        return UsageResult(str(source_id), accepted=True,
                           duplicate=bool(payload.get("duplicate")))

    def can_update(self, version=None, *, release_date=None, channel="stable",
                   product_code=None) -> UpdateDecision:
        """Maintenance/update eligibility, separate from runtime rights (LIC-06)."""
        version = str(version or "")
        if product_code is not None and product_code != self.product_code:
            return UpdateDecision(False, PRODUCT_MISMATCH, version, channel)
        if self._grant is None:
            return UpdateDecision(False, NO_GRANT, version, channel)
        return self._can_update_for(self._grant, version, release_date, channel)

    def _can_update_for(self, grant, version, release_date, channel):
        payload = grant.payload
        grant_channel = str(payload.get("update_channel") or "stable")
        if _CHANNEL_RANK.get(channel, 99) > _CHANNEL_RANK.get(grant_channel, 0):
            return UpdateDecision(False, CHANNEL_MISMATCH, version, channel)
        updates_until = grant.updates_until
        when = parse_time(release_date) if release_date else self._clock()
        if updates_until is not None and when > updates_until:
            return UpdateDecision(False, MAINTENANCE_EXPIRED, version, channel)
        max_version = payload.get("max_eligible_version")
        if max_version and version and _version_key(version) > _version_key(max_version):
            return UpdateDecision(False, VERSION_NOT_ELIGIBLE, version, channel)
        return UpdateDecision(True, OK, version, channel)

    def deactivate(self) -> DeactivationResult:
        """Release this installation binding. Cached access is cleared only
        after SLE acknowledges; offline, the release stays pending."""
        idempotency = hashlib.sha256(
            f"sle-deactivate:{self.instance_uuid}".encode()).hexdigest()
        try:
            self._request("POST", "/v1/licenses/deactivate", None,
                          idempotency_key=idempotency)
        except SleError as exc:
            if exc.code in (SERVICE_UNAVAILABLE, RATE_LIMITED):
                self._pending_deactivate = True
                self._save_state()
                return DeactivationResult(False, pending=True, reason=PENDING_RELEASE)
            raise
        self._grant = None
        self.credential = None
        self._pending_deactivate = False
        self._save_state()
        return DeactivationResult(True)

    # capacity error passthrough name kept for callers mapping server codes
    capacity_exhausted_code = CAPACITY_EXHAUSTED


class LicenseContext:
    """Tenant-scoped view returned by :meth:`SleClient.for_tenant`."""

    def __init__(self, client: SleClient, tenant_id: str, credential=None):
        self._client = client
        self.tenant_id = tenant_id
        self._credential = credential
        self._grant = None

    @property
    def grant(self):
        return self._grant

    def sync(self) -> SyncResult:
        # Sync through a throwaway binding so another tenant's grant is never
        # mixed into the client's own (self-hosted) state.
        client = self._client
        body = {"product_code": client.product_code, "tenant_id": self.tenant_id,
                "installation_id": None,
                "current_revision": self._grant.revision if self._grant else None}
        try:
            payload = client._request("POST", "/v1/licenses/sync", body,
                                      credential=self._credential)
        except SleError as exc:
            if exc.code in (SERVICE_UNAVAILABLE, RATE_LIMITED) \
                    and self._grant is not None \
                    and self._grant.usable_at(client.now()):
                return SyncResult(self._grant, changed=False, stale=True,
                                  reason=exc.code)
            raise
        signed = client._signed_grant_from(payload)
        if signed is None:
            if payload.get("unchanged") and self._grant is not None:
                return SyncResult(self._grant, changed=False)
            status = payload.get("status")
            if status in ("suspended", "revoked"):
                raise SleError(
                    LICENSE_SUSPENDED if status == "suspended" else LICENSE_REVOKED,
                    f"license is {status}")
            raise SleError(SERVICE_UNAVAILABLE, "sync response missing signed grant")
        grant = verify_grant(signed, client.public_keys,
                             expected_product=client.product_code,
                             expected_tenant=self.tenant_id, now=client.now())
        if self._grant is not None and grant.revision < self._grant.revision:
            raise SleError(OLDER_REVISION, "grant revision went backwards; keeping current grant")
        changed = self._grant is None or grant.revision != self._grant.revision
        self._grant = grant
        return SyncResult(grant, changed=changed)

    def has_feature(self, feature) -> FeatureDecision:
        if self._grant is None:
            return FeatureDecision(False, NO_GRANT, feature)
        return self._grant.has_feature(feature, self._client.now())

    def get_limit(self, feature) -> Limit:
        if self._grant is None:
            return Limit(feature=feature, allowance=0, known=False,
                         reason=NO_GRANT)
        return self._grant.get_limit(feature, self._client.now())

    def report_usage(self, meter_code, quantity, **kwargs) -> UsageResult:
        kwargs.setdefault("tenant_id", self.tenant_id)
        kwargs.setdefault("credential", self._credential)
        return self._client.report_usage(meter_code, quantity, **kwargs)

    def can_update(self, version=None, **kwargs) -> UpdateDecision:
        if self._grant is None:
            return UpdateDecision(False, NO_GRANT, str(version or ""))
        if kwargs.get("product_code") is not None and kwargs["product_code"] != self._client.product_code:
            return UpdateDecision(False, PRODUCT_MISMATCH, str(version or ""))
        return self._client._can_update_for(
            self._grant, str(version or ""), kwargs.get("release_date"),
            kwargs.get("channel", "stable"))

    def deactivate(self) -> DeactivationResult:
        raise SleError(INVALID_REQUEST,
                       "deactivate applies to a self-hosted installation, not a cloud tenant context")
