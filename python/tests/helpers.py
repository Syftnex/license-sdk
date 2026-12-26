"""Test-only Ed25519 signer (RFC 8032) + grant factory + fake SLE transport.

The SDK itself never signs; this exists so tests can mint grants without any
third-party package. The seed below is a throwaway test key, never production.
"""

import hashlib
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from syftnex_sle.grant import b64url_encode, signing_bytes  # noqa: E402

_Q = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _Q - 2, _Q)) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)

TEST_SEED = bytes.fromhex(
    "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")  # RFC 8032 test 1
TEST_KEY_ID = "sle-test-1"
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


def _xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _Q - 2, _Q)
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = (x * _I) % _Q
    if x % 2 != 0:
        x = _Q - x
    return x


_BY = (4 * pow(5, _Q - 2, _Q)) % _Q
_B = (_xrecover(_BY), _BY)


def _edwards(p, q):
    x1, y1 = p
    x2, y2 = q
    x3 = (x1 * y2 + x2 * y1) * pow(1 + _D * x1 * x2 * y1 * y2, _Q - 2, _Q) % _Q
    y3 = (y1 * y2 + x1 * x2) * pow(1 - _D * x1 * x2 * y1 * y2, _Q - 2, _Q) % _Q
    return x3, y3


def _scalarmult(p, e):
    if e == 0:
        return (0, 1)
    q = _scalarmult(p, e // 2)
    q = _edwards(q, q)
    return _edwards(q, p) if e & 1 else q


def _encode_point(p):
    x, y = p
    bits = y | ((x & 1) << 255)
    return bits.to_bytes(32, "little")


def _secret_expand(seed):
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(seed=TEST_SEED):
    a, _ = _secret_expand(seed)
    return _encode_point(_scalarmult(_B, a))


def sign(message, seed=TEST_SEED):
    a, prefix = _secret_expand(seed)
    pub = public_key(seed)
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_point = _encode_point(_scalarmult(_B, r))
    k = int.from_bytes(hashlib.sha512(r_point + pub + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return r_point + s.to_bytes(32, "little")


def iso(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_payload(**overrides):
    payload = {
        "license_id": "lic_01JXYZ",
        "product": "example-product",
        "tenant_id": "ten_01JABC",
        "deployment": "self_hosted",
        "installation_id": "inst-1",
        "revision": 3,
        "state": "active",
        "features": {"payroll": True, "attendance": True, "recruitment": True},
        "limits": {
            "active_employees": {"unit": "employees", "policy": "hard", "allowance": 45.0, "ceiling": None, "quantity": 45.0},
            "storage_gb": {"unit": "GB", "policy": "unlimited", "allowance": None},
            "api_calls": {"unit": "calls", "policy": "billable_excess", "allowance": 10000},
            "biometric_devices": {"unit": "devices", "policy": "hard", "allowance": 0},
        },
        "issued_at": iso(NOW - timedelta(hours=1)),
        "expires_at": iso(NOW + timedelta(days=300)),
        "grace_until": iso(NOW + timedelta(days=315)),
        "offline_until": iso(NOW + timedelta(days=7)),
        "support_until": iso(NOW + timedelta(days=300)),
        "updates_until": iso(NOW + timedelta(days=300)),
        "update_channel": "stable",
        "max_eligible_version": None,
    }
    payload.update(overrides)
    return payload


def make_signed(payload=None, key_id=TEST_KEY_ID, seed=TEST_SEED, **overrides):
    payload = payload if payload is not None else make_payload(**overrides)
    import base64 as _b64
    return {
        "algorithm": "Ed25519",
        "key_id": key_id,
        "payload": payload,
        "signature": _b64.b64encode(sign(signing_bytes(payload), seed)).decode(),
    }


PUBLIC_KEYS = {TEST_KEY_ID: b64url_encode(public_key())}


class FakeTransport:
    """Records requests; ``handler(method, path, body, headers) -> (status, json)``
    may raise SleError to simulate a network failure."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        path = url.split("/v1/", 1)[-1]
        path = "/v1/" + path if not url.endswith(path) or "/v1/" in url else path
        self.requests.append({"method": method, "url": url, "path": path,
                              "headers": dict(headers), "body": body})
        status, payload = self.handler(method, path, body, headers)
        return status, {}, payload
