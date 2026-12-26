# syftnex-sle (Python SDK)

SLE client for Syftnex HR (cloud + self-hosted). Python ≥ 3.10, no hard
dependencies (stdlib transport; Ed25519 verification uses `cryptography`
when installed — `pip install syftnex-sle[crypto]` — and otherwise a bundled
pure-Python RFC 8032 verifier).

```python
from syftnex_sle import SleClient

client = SleClient(
    "https://license.syftnex.com", "hr-payroll",
    public_keys={"sle-2026-01": "<base64 Ed25519 public key>"},
    cache_path="/var/lib/hr/sle-state.json",  # grant + credential, 0600
)

# Self-hosted: once, with the one-time activation secret from the portal.
client.activate(secret, instance_uuid=persisted_uuid, app_version="1.2.0",
                host="hr.example.com")

# Everywhere: gate routes, jobs, exports and integrations.
if client.has_feature("payroll").allowed: ...
limit = client.get_limit("active_employees")   # allowance / unit / policy
client.sync()                                  # e.g. daily + manual action
client.report_usage("active_employees", 45, source_id="2026-12-27")
client.can_update("1.3.0", release_date=release_date)
client.deactivate()

# Cloud: tenant context must be server-verified, never a raw browser ID.
ctx = client.for_tenant(tenant_id, credential=product_credential)
ctx.has_feature("attendance")
```

Decisions carry a stable `reason` code; failures raise `SleError` with
`.code` and a safe `.recovery` action. See `../WIRE_FORMAT.md`.

License: Apache License 2.0 — see [LICENSE](LICENSE).
