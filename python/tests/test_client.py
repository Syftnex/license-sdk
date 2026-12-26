import os
import tempfile
import unittest
from datetime import timedelta

from helpers import NOW, PUBLIC_KEYS, FakeTransport, iso, make_signed
from syftnex_sle import SleClient, SleError


def client(transport, **kwargs):
    kwargs.setdefault("clock", lambda: NOW)
    kwargs.setdefault("sleep", lambda _s: None)
    kwargs.setdefault("jitter", lambda _a, _b: 0)
    return SleClient("https://license.syftnex.com", "example-product", PUBLIC_KEYS,
                     transport=transport, **kwargs)


def activated(handler=None, **kwargs):
    def default(method, path, body, headers):
        if path.endswith("/licenses/activate"):
            return 200, {"installation_id": "inst-1",
                         "installation_credential": "cred-1",
                         "grant": make_signed(), "retry": False}
        return handler(method, path, body, headers)
    transport = FakeTransport(default)
    sdk = client(transport, **kwargs)
    sdk.activate("act-secret", installation_id="inst-1", app_version="1.2.0",
                 host="hr.example.com")
    return sdk, transport


class ActivateTest(unittest.TestCase):
    def test_activate_stores_credential_and_grant(self):
        sdk, transport = activated()
        self.assertEqual(sdk.credential, "cred-1")
        self.assertTrue(sdk.has_feature("payroll").allowed)
        request = transport.requests[0]
        self.assertEqual(request["body"]["host"], "hr.example.com")
        self.assertIn("Idempotency-Key", request["headers"])
        self.assertNotIn("Authorization", request["headers"])

    def test_activate_retry_same_idempotency_key(self):
        sdk, transport = activated()
        sdk.activate("act-secret", installation_id="inst-1")
        keys = [r["headers"]["Idempotency-Key"] for r in transport.requests]
        self.assertEqual(keys[0], keys[1])

    def test_capacity_error_is_stable_and_not_retried(self):
        calls = []

        def handler(method, path, body, headers):
            calls.append(path)
            return 409, {"code": "capacity_exhausted", "message": "no seats",
                         "request_id": "req-1"}

        sdk = client(FakeTransport(handler))
        with self.assertRaises(SleError) as ctx:
            sdk.activate("act-secret", installation_id="inst-1")
        self.assertEqual(ctx.exception.code, "capacity_exhausted")
        self.assertEqual(len(calls), 1)


class SyncTest(unittest.TestCase):
    def test_sync_replaces_with_newer_revision(self):
        def handler(method, path, body, headers):
            return 200, {"grant": make_signed(revision=4, features={"payroll": True, "loans": True})}
        sdk, _ = activated(handler)
        result = sdk.sync()
        self.assertTrue(result.changed)
        self.assertTrue(sdk.has_feature("loans").allowed)

    def test_sync_rejects_older_revision(self):
        def handler(method, path, body, headers):
            return 200, {"grant": make_signed(revision=2)}
        sdk, _ = activated(handler)
        with self.assertRaises(SleError) as ctx:
            sdk.sync()
        self.assertEqual(ctx.exception.code, "older_revision")
        self.assertEqual(sdk.grant.revision, 3)

    def test_sync_unavailable_keeps_valid_cached_grant(self):
        def handler(method, path, body, headers):
            raise SleError("service_unavailable", "down", retryable=True)
        sdk, _ = activated(handler)
        result = sdk.sync()
        self.assertTrue(result.stale)
        self.assertTrue(sdk.has_feature("payroll").allowed)

    def test_sync_unavailable_after_offline_window_raises(self):
        def handler(method, path, body, headers):
            if path.endswith("/licenses/activate"):
                return 200, {"installation_id": "inst-1",
                             "installation_credential": "cred-1",
                             "grant": make_signed(
                                 offline_until=iso(NOW - timedelta(hours=1)))}
            raise SleError("service_unavailable", "down", retryable=True)
        sdk = client(FakeTransport(handler))
        sdk.activate("k", installation_id="inst-1")
        with self.assertRaises(SleError):
            sdk.sync()
        self.assertEqual(sdk.has_feature("payroll").reason, "offline_window_expired")

    def test_transient_5xx_retried_with_backoff(self):
        attempts = {"n": 0}

        def handler(method, path, body, headers):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return 503, {"code": "service_unavailable", "message": "busy"}
            return 200, {"unchanged": True, "revision": 3}
        sdk, _ = activated(handler)
        self.assertFalse(sdk.sync().changed)
        self.assertEqual(attempts["n"], 3)


def client_with_grant(signed, handler=None, **kwargs):
    """Client activated with a specific grant; handler serves later calls."""
    def dispatch(method, path, body, headers):
        if path.endswith("/licenses/activate"):
            return 200, {"installation_id": "inst-1",
                         "installation_credential": "cred-1",
                         "grant": signed, "retry": False}
        return handler(method, path, body, headers)
    transport = FakeTransport(dispatch)
    sdk = client(transport, **kwargs)
    sdk.activate("act-secret", installation_id="inst-1")
    return sdk, transport


GRACE_GRANT = dict(
    state="grace", issued_at=iso(NOW - timedelta(hours=1)),
    expires_at=iso(NOW - timedelta(days=1)),
    grace_until=iso(NOW + timedelta(days=14)),
    offline_until=iso(NOW - timedelta(days=1)))  # before issue (AT-06)


class GraceSyncTest(unittest.TestCase):
    def test_grace_sync_stale_then_renewal(self):
        mode = {"fail": True}

        def handler(method, path, body, headers):
            if mode["fail"]:
                raise SleError("service_unavailable", "down", retryable=True)
            return 200, {"grant": make_signed(revision=4)}  # renewed, active
        sdk, _ = client_with_grant(make_signed(**GRACE_GRANT), handler)
        decision = sdk.has_feature("payroll")
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reason, "grace_period")
        self.assertEqual(sdk.get_limit("active_employees").reason, "grace_period")
        # Failed sync keeps the usable grace grant (stale), not a denial.
        result = sdk.sync()
        self.assertTrue(result.stale)
        self.assertTrue(sdk.has_feature("payroll").allowed)
        # Renewal replaces grace with active rights.
        mode["fail"] = False
        result = sdk.sync()
        self.assertTrue(result.changed)
        self.assertEqual(sdk.has_feature("payroll").reason, "ok")
        self.assertEqual(sdk.get_limit("active_employees").allowance, 45.0)

    def test_expired_sync_not_revived_by_failure(self):
        def handler(method, path, body, headers):
            raise SleError("service_unavailable", "down", retryable=True)
        sdk, _ = client_with_grant(make_signed(
            state="expired", expires_at=iso(NOW - timedelta(days=20)),
            grace_until=iso(NOW - timedelta(days=5))), handler)
        self.assertEqual(sdk.has_feature("payroll").reason, "license_expired")
        limit = sdk.get_limit("active_employees")
        self.assertEqual((limit.allowance, limit.reason), (0, "license_expired"))
        with self.assertRaises(SleError):
            sdk.sync()

    def test_perpetual_expired_maintenance(self):
        sdk, _ = client_with_grant(make_signed(
            expires_at=None, grace_until=None,
            updates_until=iso(NOW - timedelta(days=1))))
        self.assertTrue(sdk.has_feature("payroll").allowed)
        self.assertEqual(sdk.get_limit("active_employees").allowance, 45.0)
        self.assertEqual(sdk.can_update("2.0.0", release_date=NOW).reason,
                         "maintenance_expired")


class TenantTest(unittest.TestCase):
    def test_for_tenant_scopes_checks(self):
        def handler(method, path, body, headers):
            return 200, {"grant": make_signed(
                deployment="cloud", installation_id=None)}
        transport = FakeTransport(handler)
        sdk = client(transport, credential="product-cred")
        context = sdk.for_tenant("ten_01JABC")
        self.assertTrue(context.has_feature("attendance").allowed)
        self.assertEqual(context.get_limit("active_employees").allowance, 45)
        # Tenant grant does not leak into the client's own binding.
        self.assertIsNone(sdk.grant)
        # Exact cloud contract the backend endpoint must match.
        request = transport.requests[0]
        self.assertTrue(request["path"].endswith("/licenses/sync"))
        self.assertEqual(request["body"], {
            "product_code": "example-product", "tenant_id": "ten_01JABC",
            "installation_id": None, "current_revision": None})
        self.assertEqual(request["headers"]["Authorization"],
                         "Bearer product-cred")

    def test_for_tenant_denied_and_binding_mismatch(self):
        def denied(method, path, body, headers):
            return 403, {"code": "forbidden", "message": "tenant not entitled",
                         "request_id": "req-9"}
        sdk = client(FakeTransport(denied), credential="product-cred")
        with self.assertRaises(SleError) as ctx:
            sdk.for_tenant("ten_01JABC")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status, 403)
        self.assertIsNone(sdk.grant)
        self.assertEqual(sdk.has_feature("payroll").reason, "no_grant")

        def wrong_tenant(method, path, body, headers):
            return 200, {"grant": make_signed(
                deployment="cloud", installation_id=None,
                tenant_id="ten_other")}
        sdk2 = client(FakeTransport(wrong_tenant), credential="product-cred")
        with self.assertRaises(SleError) as ctx2:
            sdk2.for_tenant("ten_01JABC")
        self.assertEqual(ctx2.exception.code, "binding_mismatch")


class UsageUpdateDeactivateTest(unittest.TestCase):
    def test_report_usage_idempotent_and_conflict(self):
        seen = {}

        def handler(method, path, body, headers):
            key = body["source_ref"]
            if key in seen and seen[key] != body["quantity"]:
                return 409, {"code": "usage_conflict", "message": "conflict"}
            duplicate = key in seen
            seen[key] = body["quantity"]
            return 200, {"duplicate": duplicate}
        sdk, transport = activated(handler)
        first = sdk.report_usage("active_employees", 45, source_id="2026-12-27")
        retry = sdk.report_usage("active_employees", 45, source_id="2026-12-27")
        self.assertFalse(first.duplicate)
        self.assertTrue(retry.duplicate)
        usage_requests = [r for r in transport.requests if r["path"].endswith("/usage")]
        self.assertEqual(usage_requests[0]["headers"]["Idempotency-Key"],
                         usage_requests[1]["headers"]["Idempotency-Key"])
        self.assertEqual(usage_requests[0]["body"]["license_id"], "lic_01JXYZ")
        with self.assertRaises(SleError) as ctx:
            sdk.report_usage("active_employees", 46, source_id="2026-12-27")
        self.assertEqual(ctx.exception.code, "usage_conflict")
        with self.assertRaises(SleError):
            sdk.report_usage("active_employees", -1, source_id="x")

    def test_can_update(self):
        sdk, _ = activated()
        self.assertTrue(sdk.can_update("1.3.0", release_date=NOW).allowed)
        late = sdk.can_update("2.0.0", release_date=NOW + timedelta(days=400))
        self.assertEqual(late.reason, "maintenance_expired")
        self.assertEqual(sdk.can_update("1.3.0", channel="beta").reason,
                         "channel_mismatch")
        # Runtime rights are separate from maintenance (LIC-06).
        self.assertTrue(sdk.has_feature("payroll").allowed)

    def test_deactivate_clears_after_ack_and_pends_offline(self):
        sdk, _ = activated(lambda m, p, b, h: (200, {"released": True}))
        self.assertTrue(sdk.deactivate().released)
        self.assertIsNone(sdk.grant)
        self.assertEqual(sdk.has_feature("payroll").reason, "no_grant")

        def offline(method, path, body, headers):
            raise SleError("service_unavailable", "down", retryable=True)
        sdk2, _ = activated(offline)
        result = sdk2.deactivate()
        self.assertTrue(result.pending)
        self.assertIsNotNone(sdk2.grant)  # not cleared before acknowledgment


class CacheTest(unittest.TestCase):
    def test_state_round_trip_and_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "sle-state.json")
            sdk, _ = activated(cache_path=cache)
            self.assertEqual(oct(os.stat(cache).st_mode)[-3:], "600")
            with open(cache, encoding="utf-8") as handle:
                # Float quantities survive on disk (45.0, not 45) so the
                # cached grant still verifies after a restart (AT-05).
                self.assertIn('"allowance": 45.0', handle.read())
            restored = client(FakeTransport(lambda *a: (200, {})), cache_path=cache)
            self.assertEqual(restored.credential, "cred-1")
            self.assertTrue(restored.has_feature("payroll").allowed)
            self.assertIsInstance(
                restored.get_limit("active_employees").allowance, float)

            with open(cache, encoding="utf-8") as handle:
                state = handle.read().replace('"payroll"', '"loans"')
            with open(cache, "w", encoding="utf-8") as handle:
                handle.write(state)
            tampered = client(FakeTransport(lambda *a: (200, {})), cache_path=cache)
            self.assertIsNone(tampered.grant)


if __name__ == "__main__":
    unittest.main()


class ActivateRetrySeatTest(unittest.TestCase):
    def test_retry_same_binding_consumes_no_seat(self):
        seats = {}  # instance_uuid -> installation_id, fake backend

        def handler(method, path, body, headers):
            binding = body["instance_uuid"]
            if binding in seats:  # same-binding retry: no new seat/credential
                return 200, {"installation_id": seats[binding],
                             "grant": make_signed(), "retry": True}
            seats[binding] = "inst-1"
            return 200, {"installation_id": "inst-1",
                         "installation_credential": "cred-1",
                         "grant": make_signed(), "retry": False}
        transport = FakeTransport(handler)
        sdk = client(transport)
        first = sdk.activate("act-secret", instance_uuid="uuid-1")
        retry = sdk.activate("act-secret", instance_uuid="uuid-1")
        self.assertEqual(len(seats), 1)
        self.assertEqual(retry.installation_id, first.installation_id)
        self.assertEqual(retry.installation_credential, "cred-1")
        keys = [r["headers"]["Idempotency-Key"] for r in transport.requests]
        self.assertEqual(keys[0], keys[1])


class ActivateRetryCredentialTest(unittest.TestCase):
    def test_retry_without_credential_keeps_stored(self):
        # Backend retry response omits installation_credential (LIC-02).
        def handler(method, path, body, headers):
            return 200, {"installation_id": "inst-1", "grant": make_signed(),
                         "retry": True}
        sdk, _ = activated(handler)
        result = sdk.activate("act-secret", instance_uuid="inst-1")
        self.assertEqual(result.installation_credential, "cred-1")
