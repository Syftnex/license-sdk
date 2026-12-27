# syftnex-sle

[![PyPI version](https://img.shields.io/pypi/v/syftnex-sle.svg)](https://pypi.org/project/syftnex-sle/)
[![Python versions](https://img.shields.io/pypi/pyversions/syftnex-sle.svg)](https://pypi.org/project/syftnex-sle/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/Syftnex/license-sdk/blob/main/LICENSE)

Python client for the Syftnex License Engine. Requires Python 3.10 or
later and has no required dependencies. Ed25519 grant verification uses
the `cryptography` package when installed and falls back to a bundled
verifier otherwise.

## Installation

```bash
pip install syftnex-sle
# or, with the cryptography-backed verifier:
pip install "syftnex-sle[crypto]"
```

## Usage

```python
from syftnex_sle import SleClient

client = SleClient(
    "https://license.syftnex.com", "your-product-code",
    public_keys={"sle-2026-01": "<base64 Ed25519 public key>"},
    cache_path="/var/lib/your-product/license-state.json",
)

# Self-hosted installations activate once with the one-time secret
# issued in the customer portal.
client.activate(secret, instance_uuid=persisted_uuid, app_version="1.2.0",
                host="app.example.com")

if client.has_feature("reports").allowed:
    ...

limit = client.get_limit("active_users")
client.sync()
client.report_usage("active_users", 45, source_id="2026-12-27")
client.can_update("1.3.0", release_date=release_date)
client.deactivate()
```

For cloud deployments, request a tenant-scoped context using a tenant
ID your server has already verified:

```python
ctx = client.for_tenant(tenant_id, credential=product_credential)
ctx.has_feature("reports")
```

Feature and limit checks return a decision with a stable `reason`
code. Failures raise `SleError` with a `code` and a `recovery` message
suitable for showing to an operator. See the
[wire format](https://github.com/Syftnex/license-sdk/blob/main/WIRE_FORMAT.md)
for the grant structure, endpoints and error codes, and the
[repository README](https://github.com/Syftnex/license-sdk#readme) for
offline, grace-period and upgrade behaviour.

## License

Apache License 2.0. See
[LICENSE](https://github.com/Syftnex/license-sdk/blob/main/LICENSE).
