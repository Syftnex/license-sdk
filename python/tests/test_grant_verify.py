import copy
import json
import os
import unittest
from datetime import timedelta

from helpers import NOW, PUBLIC_KEYS, TEST_KEY_ID, iso, make_payload, make_signed, public_key
from syftnex_sle import SleError, verify_grant
from syftnex_sle._ed25519 import _pure_verify, verify
from syftnex_sle.grant import b64url_encode, canonical_json


class Ed25519VectorTest(unittest.TestCase):
    def test_rfc8032_test_vector_1(self):
        # RFC 8032 section 7.1, TEST 1 (empty message).
        pub = bytes.fromhex(
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig = bytes.fromhex(
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
        self.assertTrue(_pure_verify(pub, sig, b""))
        self.assertTrue(verify(pub, sig, b""))
        self.assertFalse(_pure_verify(pub, sig, b"x"))


class GrantVerifyTest(unittest.TestCase):
    def test_valid_grant(self):
        grant = verify_grant(make_signed(), PUBLIC_KEYS, now=NOW)
        self.assertEqual(grant.revision, 3)
        self.assertEqual(grant.product_code, "example-product")

    def test_tampered_payload_rejected(self):
        signed = make_signed()
        signed["payload"] = copy.deepcopy(signed["payload"])
        signed["payload"]["features"]["loans"] = True
        with self.assertRaises(SleError) as ctx:
            verify_grant(signed, PUBLIC_KEYS, now=NOW)
        self.assertEqual(ctx.exception.code, "invalid_signature")

    def test_unknown_key_rejected_and_rotation_set_accepted(self):
        signed = make_signed()
        with self.assertRaises(SleError) as ctx:
            verify_grant(signed, {"sle-2027-01": PUBLIC_KEYS[TEST_KEY_ID]}, now=NOW)
        self.assertEqual(ctx.exception.code, "unknown_key")
        # Rotation: old + new key both trusted during the overlap (SDK-02).
        rotated = {"sle-2027-01": b64url_encode(bytes(32)), **PUBLIC_KEYS}
        self.assertEqual(verify_grant(signed, rotated, now=NOW).key_id, TEST_KEY_ID)

    def test_binding_mismatch(self):
        with self.assertRaises(SleError) as ctx:
            verify_grant(make_signed(), PUBLIC_KEYS, expected_tenant="ten_other", now=NOW)
        self.assertEqual(ctx.exception.code, "binding_mismatch")

    def test_key_formats(self):
        signed = make_signed()
        for key in (public_key(), public_key().hex(), b64url_encode(public_key())):
            self.assertEqual(
                verify_grant(signed, {TEST_KEY_ID: key}, now=NOW).revision, 3)

    def test_shared_example_grant(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "examples",
                            "grant.example.json")
        with open(path, encoding="utf-8") as handle:
            example = json.load(handle)
        grant = verify_grant(example["signed_grant"], example["public_keys"],
                             now=NOW)
        self.assertEqual(grant.product_code, "example-product")
        self.assertTrue(grant.has_feature("payroll", NOW).allowed)


class GrantStateTest(unittest.TestCase):
    def grant(self, **overrides):
        return verify_grant(make_signed(**overrides), PUBLIC_KEYS, now=NOW)

    def test_feature_decisions(self):
        grant = self.grant()
        self.assertTrue(grant.has_feature("payroll", NOW))
        self.assertEqual(grant.has_feature("loans", NOW).reason, "unknown_feature")
        self.assertFalse(grant.has_feature("loans", NOW).allowed)

    def test_limits(self):
        grant = self.grant()
        limit = grant.get_limit("active_employees")
        self.assertEqual((limit.allowance, limit.unit, limit.policy, limit.revision),
                         (45, "employees", "hard", 3))
        self.assertTrue(grant.get_limit("storage_gb").unlimited)
        self.assertEqual(grant.get_limit("biometric_devices").allowance, 0)
        unknown = grant.get_limit("nope")
        self.assertFalse(unknown.known)
        self.assertEqual(unknown.allowance, 0)

    def test_canonical_float_quantities_and_round_trip(self):
        # PHP must reproduce these exact bytes (JSON_PRESERVE_ZERO_FRACTION,
        # AT-05): 45.0 stays "45.0", 0.5 stays "0.5", int 45 stays "45".
        self.assertEqual(
            canonical_json({"allowance": 45.0, "quantity": 0.5, "n": 45}),
            b'{"allowance":45.0,"n":45,"quantity":0.5}')
        signed = make_signed(limits={
            "active_employees": {"unit": "employees", "policy": "hard",
                                 "allowance": 45.0, "ceiling": None,
                                 "quantity": 0.5}})
        # Serialize to text / plain dict and reload (cached-grant restart
        # path): floats must survive and the signature must still verify.
        reloaded = json.loads(json.dumps(signed))
        self.assertIsInstance(
            reloaded["payload"]["limits"]["active_employees"]["allowance"],
            float)
        grant = verify_grant(reloaded, PUBLIC_KEYS, now=NOW)
        self.assertEqual(grant.get_limit("active_employees", NOW).allowance, 45.0)

    def test_grace_grant_issued_during_grace_offline_before_issue(self):
        # LIC-05/AT-06: issued during grace with offline_until clamped to
        # the already-past expires_at (earlier than issued_at). The valid
        # grace grant must not be rejected as offline-expired.
        for label in ("grace", "expired"):
            grant = self.grant(
                state=label,
                issued_at=iso(NOW - timedelta(hours=1)),
                expires_at=iso(NOW - timedelta(days=1)),
                grace_until=iso(NOW + timedelta(days=14)),
                offline_until=iso(NOW - timedelta(days=1)))
            self.assertEqual(grant.state_at(NOW), "grace_period", label)
            decision = grant.has_feature("payroll", NOW)
            self.assertTrue(decision.allowed, label)
            self.assertEqual(decision.reason, "grace_period", label)
            limit = grant.get_limit("active_employees", NOW)
            self.assertEqual((limit.allowance, limit.reason), (45.0, "grace_period"))

    def test_grace_with_genuine_offline_deadline_passed(self):
        # Offline deadline genuinely inside the grace window: once it
        # passes a sync is required; stale grace access is denied as
        # offline-expired, distinct from license expiry.
        grant = self.grant(
            state="grace",
            issued_at=iso(NOW - timedelta(days=10)),
            expires_at=iso(NOW - timedelta(days=1)),
            grace_until=iso(NOW + timedelta(days=14)),
            offline_until=iso(NOW - timedelta(hours=12)))
        decision = grant.has_feature("payroll", NOW)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, "offline_window_expired")
        limit = grant.get_limit("active_employees", NOW)
        self.assertEqual((limit.allowance, limit.reason),
                         (0, "offline_window_expired"))

    def test_expiry_and_perpetual_limits(self):
        expired = self.grant(expires_at=iso(NOW - timedelta(days=20)),
                             grace_until=iso(NOW - timedelta(days=5)),
                             offline_until=iso(NOW + timedelta(days=7)))
        self.assertEqual(expired.has_feature("payroll", NOW).reason,
                         "license_expired")
        limit = expired.get_limit("active_employees", NOW)
        self.assertEqual((limit.allowance, limit.reason), (0, "license_expired"))
        self.assertFalse(expired.get_limit("storage_gb", NOW).unlimited)

        # Perpetual runtime rights with expired maintenance (LIC-06):
        # features/limits stay usable; can_update is checked at client level.
        perpetual = self.grant(expires_at=None, grace_until=None,
                               updates_until=iso(NOW - timedelta(days=1)))
        decision = perpetual.has_feature("payroll", NOW)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reason, "ok")
        self.assertEqual(perpetual.get_limit("active_employees", NOW).allowance, 45.0)

    def test_expiry_grace_offline_suspended(self):
        expired = self.grant(expires_at=iso(NOW - timedelta(days=20)),
                             grace_until=iso(NOW - timedelta(days=5)))
        self.assertEqual(expired.has_feature("payroll", NOW).reason, "license_expired")

        grace = self.grant(expires_at=iso(NOW - timedelta(days=1)),
                           grace_until=iso(NOW + timedelta(days=14)))
        decision = grace.has_feature("payroll", NOW)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reason, "grace_period")

        offline = self.grant(offline_until=iso(NOW - timedelta(hours=1)))
        self.assertEqual(offline.has_feature("payroll", NOW).reason,
                         "offline_window_expired")

        suspended = self.grant(state="suspended")
        self.assertEqual(suspended.has_feature("payroll", NOW).reason, "suspended")


if __name__ == "__main__":
    unittest.main()
